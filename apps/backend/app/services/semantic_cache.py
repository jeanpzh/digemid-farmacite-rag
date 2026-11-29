"""Provenance-aware exact + guarded semantic answer cache (#11)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import logging
import math
import re
from typing import Any, Literal

from sqlalchemy import Engine, text

from app.schemas.chat_events import Citation
from app.services.hybrid_fusion import extract_literal_signals, normalize_literal_text
from app.services.turn_metrics import stage_if_active
from app.settings import settings

logger = logging.getLogger(__name__)

CacheStatus = Literal["miss", "exact_hit", "semantic_hit", "bypass"]

# Clinical identity vocabularies that MUST match exactly for a semantic hit.
# Any difference in active ingredient, salt, dosage form, strength, population, or
# intent produces a different guard_hash and prevents unsafe cross-product collisions.
_PRODUCT_AND_SALT_TOKENS: frozenset[str] = frozenset(
    {
        "acetilsalicilico",
        "ambroxol",
        "anhidro",
        "bencidamina",
        "bismuto",
        "butilbromuro",
        "cafeina",
        "calcico",
        "clorhidrato",
        "clotrimazol",
        "dextran",
        "dextrometorfano",
        "diclofenaco",
        "dietilamina",
        "dimenhidrinato",
        "dobesilato",
        "epolamina",
        "fenilefrina",
        "fexofenadina",
        "guaifenesina",
        "hidrocloruro",
        "hidroxido",
        "hipromelosa",
        "ibuprofeno",
        "lidocaina",
        "magaldrato",
        "magnesio",
        "naproxeno",
        "nbutilbromuro",
        "paracetamol",
        "simeticona",
        "sodico",
        "terbinafina",
    }
)

_FORM_TOKENS: frozenset[str] = frozenset(
    {
        "blanda",
        "bucal",
        "capsula",
        "capsulas",
        "comprimido",
        "comprimidos",
        "crema",
        "gel",
        "gotas",
        "jarabe",
        "oral",
        "parche",
        "polvo",
        "pomada",
        "pulverizacion",
        "rectal",
        "recubierta",
        "solucion",
        "spray",
        "suspension",
        "tableta",
        "tabletas",
        "transdermico",
        "vaginal",
    }
)

_POPULATION_TOKENS: frozenset[str] = frozenset(
    {
        "adolescente",
        "adolescentes",
        "adulto",
        "adultos",
        "anciano",
        "ancianos",
        "bebe",
        "bebes",
        "embarazada",
        "embarazo",
        "gestante",
        "hepatico",
        "infantil",
        "lactancia",
        "lactante",
        "mayor",
        "mayores",
        "menor",
        "menores",
        "nino",
        "ninos",
        "pediatria",
        "pediatrico",
        "renal",
    }
)

_INTENT_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("maximum_dose", ("dosis maxima", "maximo diario", "maxima diaria", "tope diario", "cuanto maximo")),
    ("contraindications", ("contraindicacion", "contraindicado", "advertencia", "precaucion", "no debe usar")),
    ("adverse_effects", ("efecto adverso", "efectos adversos", "reaccion adversa", "efecto secundario")),
    ("interactions", ("interaccion", "interactua", "combinar con", "junto con")),
    ("overdose", ("sobredosis", "intoxicacion")),
    ("dosage", ("posologia", "dosis", "intervalo", "cada cuantas horas", "cuantas veces", "como se toma", "como se aplica", "como se usa", "como se administra")),
    ("indications", ("para que sirve", "indicado", "indicaciones", "tratamiento de", "que regula", "objeto de la ley", "que dispone")),
)


@dataclass(frozen=True)
class CacheGuardSignature:
    normalized_question: str
    exact_key: str
    guard_hash: str
    products: tuple[str, ...]
    strengths: tuple[str, ...]
    forms: tuple[str, ...]
    populations: tuple[str, ...]
    regulatory_ids: tuple[str, ...]
    intent: str


@dataclass(frozen=True)
class CacheLookupResult:
    status: CacheStatus
    answer_text: str | None = None
    citations: list[Citation] | None = None
    similarity: float | None = None
    collection_revision: int = 1
    entry_id: int | None = None


def extract_cache_guard_signature(
    question: str,
    *,
    collection: str = "digemid",
    pipeline_version: str = "v1",
) -> CacheGuardSignature:
    """Build deterministic exact key and strict clinical identity guard hash."""
    signals = extract_literal_signals(question)
    norm = signals.normalized_query
    tokens = set(re.findall(r"[a-z0-9]+", norm))

    products = tuple(sorted(tokens & _PRODUCT_AND_SALT_TOKENS))
    forms = tuple(sorted(tokens & _FORM_TOKENS))
    populations = tuple(sorted(tokens & _POPULATION_TOKENS))
    strengths = tuple(sorted(set(signals.strength_phrases)))
    # Also capture standalone dosage numbers like "240", "40", "500", "325" when adjacent to units/product
    numeric_tokens = tuple(sorted(set(re.findall(r"\b\d+(?:\.\d+)?\b", norm))))
    reg_ids = tuple(sorted(set(signals.regulatory_ids)))

    intent = "general"
    for intent_name, triggers in _INTENT_RULES:
        if any(trigger in norm for trigger in triggers):
            intent = intent_name
            break

    exact_key = sha256(f"{collection}:{pipeline_version}:{norm}".encode("utf-8")).hexdigest()
    guard_payload = "|".join(
        [
            f"prod={','.join(products)}",
            f"str={','.join(strengths)}",
            f"num={','.join(numeric_tokens)}",
            f"form={','.join(forms)}",
            f"pop={','.join(populations)}",
            f"reg={','.join(reg_ids)}",
            f"intent={intent}",
        ]
    )
    guard_hash = sha256(guard_payload.encode("utf-8")).hexdigest()

    return CacheGuardSignature(
        normalized_question=norm,
        exact_key=exact_key,
        guard_hash=guard_hash,
        products=products,
        strengths=strengths,
        forms=forms,
        populations=populations,
        regulatory_ids=reg_ids,
        intent=intent,
    )


def cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def invalidate_collection_cache(
    connection_or_session: Any,
    *,
    collection: str,
    replaced_doc_hash: str | None = None,
) -> int:
    """Bump collection revision and evict stale cache rows inside the publish transaction."""
    new_revision = connection_or_session.execute(
        text(
            """
            INSERT INTO rag.collection_revisions (collection, revision, updated_at)
            VALUES (:collection, 2, now())
            ON CONFLICT (collection)
            DO UPDATE SET revision = rag.collection_revisions.revision + 1,
                          updated_at = now()
            RETURNING revision
            """
        ),
        {"collection": collection},
    ).scalar_one()

    if replaced_doc_hash:
        connection_or_session.execute(
            text(
                """
                DELETE FROM rag.answer_cache
                WHERE collection = :collection
                  AND (
                      collection_revision < :new_revision
                      OR :doc_hash = ANY(cited_doc_hashes)
                  )
                """
            ),
            {
                "collection": collection,
                "new_revision": int(new_revision),
                "doc_hash": replaced_doc_hash,
            },
        )
    else:
        connection_or_session.execute(
            text(
                """
                DELETE FROM rag.answer_cache
                WHERE collection = :collection
                  AND collection_revision < :new_revision
                """
            ),
            {
                "collection": collection,
                "new_revision": int(new_revision),
            },
        )
    return int(new_revision)


def _format_pgvector(values: list[float]) -> str:
    return "[" + ",".join(f"{v:.8f}" for v in values) + "]"


class SemanticAnswerCache:
    """Provenance-aware exact + semantic answer cache backed by PostgreSQL + pgvector."""

    def __init__(
        self,
        db_engine: Engine,
        *,
        embedding_service: Any | None = None,
        collection: str = settings.vector_collection,
        pipeline_version: str = "",
        semantic_max_distance: float = settings.semantic_cache_max_distance,
        enabled: bool = settings.semantic_cache_enabled,
    ):
        self._engine = db_engine
        self._embedding_service = embedding_service
        self.collection = collection
        self.pipeline_version = pipeline_version or (
            f"{settings.chat_provider}:{settings.model_name}:{settings.retrieval_mode}:{settings.reranker_model}"
        )
        self.semantic_max_distance = semantic_max_distance
        self.enabled = enabled

    def get_collection_revision(self) -> int:
        with self._engine.connect() as connection:
            rev = connection.execute(
                text(
                    "SELECT revision FROM rag.collection_revisions WHERE collection = :collection"
                ),
                {"collection": self.collection},
            ).scalar_one_or_none()
            return int(rev) if rev is not None else 1

    async def lookup(
        self,
        question: str,
        *,
        history: str = "",
        safety_level: str = "normal",
    ) -> tuple[CacheLookupResult, list[float] | None]:
        """Look up exact then guarded-semantic cache hit. Returns (result, optional_embedding)."""
        if not self.enabled or history.strip() or safety_level != "normal":
            return CacheLookupResult(status="bypass"), None

        sig = extract_cache_guard_signature(
            question,
            collection=self.collection,
            pipeline_version=self.pipeline_version,
        )
        if not sig.normalized_question:
            return CacheLookupResult(status="bypass"), None

        with stage_if_active("cache_lookup"):
            revision, exact_hit = await asyncio.to_thread(
                self._lookup_exact_sync, sig
            )
            if exact_hit is not None:
                return exact_hit, None

            # Semantic lookup requires a known clinical product/norm anchor so generic
            # questions never collide across unrelated medicines.
            if self._embedding_service is None or not (sig.products or sig.regulatory_ids):
                return CacheLookupResult(status="miss", collection_revision=revision), None

            query_embedding = await self._embed_query(sig.normalized_question)
            if query_embedding is None:
                return CacheLookupResult(status="miss", collection_revision=revision), None

            semantic_hit = await asyncio.to_thread(
                self._lookup_semantic_sync,
                sig,
                revision,
                query_embedding,
            )
            if semantic_hit is not None:
                return semantic_hit, query_embedding

            return CacheLookupResult(status="miss", collection_revision=revision), query_embedding

    async def store(
        self,
        *,
        question: str,
        answer_text: str,
        citations: list[Citation],
        expected_revision: int,
        query_embedding: list[float] | None = None,
    ) -> bool:
        """Persist a verified cited answer only if the collection revision has not moved."""
        if not self.enabled or not answer_text.strip() or not citations:
            return False

        sig = extract_cache_guard_signature(
            question,
            collection=self.collection,
            pipeline_version=self.pipeline_version,
        )
        if not sig.normalized_question:
            return False

        embedding = query_embedding
        if embedding is None and self._embedding_service is not None and (sig.products or sig.regulatory_ids):
            embedding = await self._embed_query(sig.normalized_question)

        cited_hashes = sorted(
            {
                c.source.document_version
                for c in citations
                if c.source.document_version and c.source.document_version != "unknown"
            }
        )
        citations_payload = [c.model_dump(mode="json") for c in citations]

        try:
            return await asyncio.to_thread(
                self._store_sync,
                sig=sig,
                expected_revision=expected_revision,
                embedding=embedding,
                answer_text=answer_text,
                citations_payload=citations_payload,
                cited_hashes=cited_hashes,
            )
        except Exception as exc:
            logger.warning("Failed to populate semantic cache (%s: %s)", type(exc).__name__, exc)
            return False

    def evict_by_question(self, question: str) -> int:
        """Remove any cached entry for this normalized question (e.g., if #1 flags a bad citation)."""
        if not self.enabled or not question.strip():
            return 0
        sig = extract_cache_guard_signature(
            question,
            collection=self.collection,
            pipeline_version=self.pipeline_version,
        )
        with self._engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    DELETE FROM rag.answer_cache
                    WHERE collection = :collection
                      AND pipeline_version = :pipeline_version
                      AND exact_key = :exact_key
                    """
                ),
                {
                    "collection": self.collection,
                    "pipeline_version": self.pipeline_version,
                    "exact_key": sig.exact_key,
                },
            )
            evicted = int(result.rowcount or 0)
            if evicted:
                logger.info(
                    "Evicted %d unverified cache row(s) after citation flag", evicted
                )
            return evicted

    async def _embed_query(self, normalized_question: str) -> list[float] | None:
        try:
            aembed_query = getattr(self._embedding_service, "aembed_query", None)
            if aembed_query is not None:
                vec = await aembed_query(normalized_question)
                return [float(x) for x in vec]
            aembed_docs = getattr(self._embedding_service, "aembed_documents", None)
            if aembed_docs is not None:
                vecs = await aembed_docs([normalized_question])
                return [float(x) for x in vecs[0]]
            embed_query = getattr(self._embedding_service, "embed_query", None)
            if embed_query is not None:
                vec = await asyncio.to_thread(embed_query, normalized_question)
                return [float(x) for x in vec]
        except Exception as exc:
            logger.warning("Cache query embedding failed (%s: %s)", type(exc).__name__, exc)
        return None

    def _verify_citations_published(self, connection: Any, cited_doc_hashes: list[str]) -> bool:
        if not cited_doc_hashes:
            return True
        published_count = connection.execute(
            text(
                """
                SELECT count(DISTINCT doc_hash)
                FROM rag.documents
                WHERE collection = :collection
                  AND publication = 'published'
                  AND doc_hash = ANY(CAST(:hashes AS text[]))
                """
            ),
            {"collection": self.collection, "hashes": cited_doc_hashes},
        ).scalar_one()
        return int(published_count) == len(set(cited_doc_hashes))

    def _lookup_exact_sync(
        self, sig: CacheGuardSignature
    ) -> tuple[int, CacheLookupResult | None]:
        with self._engine.begin() as connection:
            rev = connection.execute(
                text(
                    "SELECT revision FROM rag.collection_revisions WHERE collection = :collection"
                ),
                {"collection": self.collection},
            ).scalar_one_or_none()
            revision = int(rev) if rev is not None else 1

            row = connection.execute(
                text(
                    """
                    SELECT id, answer_text, citations_json, cited_doc_hashes
                    FROM rag.answer_cache
                    WHERE collection = :collection
                      AND pipeline_version = :pipeline_version
                      AND collection_revision = :revision
                      AND exact_key = :exact_key
                    LIMIT 1
                    """
                ),
                {
                    "collection": self.collection,
                    "pipeline_version": self.pipeline_version,
                    "revision": revision,
                    "exact_key": sig.exact_key,
                },
            ).mappings().one_or_none()

            if row is None:
                return revision, None

            cited_hashes = list(row["cited_doc_hashes"] or [])
            if not self._verify_citations_published(connection, cited_hashes):
                connection.execute(
                    text("DELETE FROM rag.answer_cache WHERE id = :id"),
                    {"id": row["id"]},
                )
                return revision, None

            connection.execute(
                text(
                    """
                    UPDATE rag.answer_cache
                    SET hit_count = hit_count + 1, last_hit_at = :now
                    WHERE id = :id
                    """
                ),
                {"id": row["id"], "now": datetime.now(timezone.utc)},
            )
            citations = [Citation.model_validate(c) for c in (row["citations_json"] or [])]
            return revision, CacheLookupResult(
                status="exact_hit",
                answer_text=str(row["answer_text"]),
                citations=citations,
                similarity=1.0,
                collection_revision=revision,
                entry_id=int(row["id"]),
            )

    def _lookup_semantic_sync(
        self,
        sig: CacheGuardSignature,
        revision: int,
        query_embedding: list[float],
    ) -> CacheLookupResult | None:
        vec_literal = _format_pgvector(query_embedding)
        with self._engine.begin() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT
                        id,
                        answer_text,
                        citations_json,
                        cited_doc_hashes,
                        (question_embedding <=> CAST(:qvec AS extensions.vector)) AS distance
                    FROM rag.answer_cache
                    WHERE collection = :collection
                      AND pipeline_version = :pipeline_version
                      AND collection_revision = :revision
                      AND guard_hash = :guard_hash
                      AND question_embedding IS NOT NULL
                    ORDER BY question_embedding <=> CAST(:qvec AS extensions.vector) ASC
                    LIMIT 1
                    """
                ),
                {
                    "collection": self.collection,
                    "pipeline_version": self.pipeline_version,
                    "revision": revision,
                    "guard_hash": sig.guard_hash,
                    "qvec": vec_literal,
                },
            ).mappings().one_or_none()

            if row is None or float(row["distance"]) > self.semantic_max_distance:
                return None

            cited_hashes = list(row["cited_doc_hashes"] or [])
            if not self._verify_citations_published(connection, cited_hashes):
                connection.execute(
                    text("DELETE FROM rag.answer_cache WHERE id = :id"),
                    {"id": row["id"]},
                )
                return None

            connection.execute(
                text(
                    """
                    UPDATE rag.answer_cache
                    SET hit_count = hit_count + 1, last_hit_at = :now
                    WHERE id = :id
                    """
                ),
                {"id": row["id"], "now": datetime.now(timezone.utc)},
            )
            citations = [Citation.model_validate(c) for c in (row["citations_json"] or [])]
            return CacheLookupResult(
                status="semantic_hit",
                answer_text=str(row["answer_text"]),
                citations=citations,
                similarity=round(1.0 - float(row["distance"]), 4),
                collection_revision=revision,
                entry_id=int(row["id"]),
            )

    def _store_sync(
        self,
        *,
        sig: CacheGuardSignature,
        expected_revision: int,
        embedding: list[float] | None,
        answer_text: str,
        citations_payload: list[dict[str, Any]],
        cited_hashes: list[str],
    ) -> bool:
        import json

        with self._engine.begin() as connection:
            # Guard against stale in-flight requests trying to populate after a publish committed.
            current_rev = connection.execute(
                text(
                    "SELECT revision FROM rag.collection_revisions WHERE collection = :collection"
                ),
                {"collection": self.collection},
            ).scalar_one_or_none()
            live_revision = int(current_rev) if current_rev is not None else 1
            if live_revision != expected_revision:
                logger.info(
                    "Skipped stale cache write: expected_revision=%d live_revision=%d",
                    expected_revision,
                    live_revision,
                )
                return False

            if not self._verify_citations_published(connection, cited_hashes):
                return False

            vec_literal = _format_pgvector(embedding) if embedding is not None else None
            connection.execute(
                text(
                    """
                    INSERT INTO rag.answer_cache (
                        collection,
                        pipeline_version,
                        collection_revision,
                        exact_key,
                        guard_hash,
                        normalized_question,
                        question_embedding,
                        answer_text,
                        citations_json,
                        cited_doc_hashes
                    )
                    VALUES (
                        :collection,
                        :pipeline_version,
                        :revision,
                        :exact_key,
                        :guard_hash,
                        :normalized_question,
                        CAST(:qvec AS extensions.vector),
                        :answer_text,
                        CAST(:citations_json AS jsonb),
                        CAST(:cited_hashes AS text[])
                    )
                    ON CONFLICT (collection, pipeline_version, collection_revision, exact_key)
                    DO NOTHING
                    """
                ),
                {
                    "collection": self.collection,
                    "pipeline_version": self.pipeline_version,
                    "revision": expected_revision,
                    "exact_key": sig.exact_key,
                    "guard_hash": sig.guard_hash,
                    "normalized_question": sig.normalized_question,
                    "qvec": vec_literal,
                    "answer_text": answer_text,
                    "citations_json": json.dumps(citations_payload, ensure_ascii=False),
                    "cited_hashes": cited_hashes,
                },
            )
            return True
