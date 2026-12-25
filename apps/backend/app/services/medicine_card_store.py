"""Versioned structured per-medicine cards with provenance, review workflow, and chat fast-path (#5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import re
import time
import unicodedata
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.schemas.chat_events import Citation, CitationLocation, CitationSource

logger = logging.getLogger(__name__)

CardStatus = Literal["draft", "reviewed", "stale"]
FieldType = Literal[
    "active_ingredient",
    "max_daily_dose",
    "contraindications",
    "pregnancy",
    "interactions",
    "dosage",
]
PopulationScope = Literal[
    "general",
    "adultos",
    "pediatrico",
    "embarazo",
    "lactancia",
    "adulto_mayor",
]
FieldStatus = Literal["candidate", "reviewed", "missing", "conflicting", "stale"]

ALLOWLIST_CHAT_INTENTS: tuple[FieldType, ...] = (
    "active_ingredient",
    "max_daily_dose",
    "contraindications",
    "pregnancy",
)

_INGREDIENT_SYNONYMS: dict[str, str] = {
    "acetaminofen": "paracetamol",
    "acetaminophen": "paracetamol",
    "aspirina": "acido acetilsalicilico",
    "aas": "acido acetilsalicilico",
    "ibuprofen": "ibuprofeno",
    "diclofenac": "diclofenaco",
    "naproxen": "naproxeno",
    "simethicone": "simeticona",
    "dimenhidrinate": "dimenhidrinato",
    "fexofenadine": "fexofenadina",
    "bismuto": "subsalicilato de bismuto",
}

_FORMULATION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("tableta recubierta", re.compile(r"\btabletas?\s+recubiertas?\b|\bcomprimidos?\s+recubiertos?\b")),
    ("tableta", re.compile(r"\btabletas?\b|\bcomprimidos?\b|\bpastillas?\b")),
    ("capsula blanda", re.compile(r"\bcapsulas?\s+blandas?\b")),
    ("capsula", re.compile(r"\bcapsulas?\b")),
    ("suspension oral", re.compile(r"\bsuspension(?:es)?(?:\s+oral)?\b")),
    ("solucion oral", re.compile(r"\bsolucion(?:\s+oral)?\b|\bgotas?\b")),
    ("jarabe", re.compile(r"\bjarabes?\b")),
    ("gel", re.compile(r"\bgel(?:es)?\b")),
    ("crema", re.compile(r"\bcremas?\b")),
    ("pomada rectal", re.compile(r"\bpomada(?:\s+rectal)?\b")),
    ("parche transdermico", re.compile(r"\bparches?(?:\s+transdermicos?)?\b")),
    ("polvo", re.compile(r"\bpolvo\b|\bsobres?\b")),
    ("solucion bucal", re.compile(r"\bpulverizacion\s+bucal\b|\bspray\s+bucal\b")),
    ("solucion", re.compile(r"\bsolucion\b")),
)

_STRENGTH_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)?)\s*(mg\s*/\s*(?:\d+\s*)?ml|mg/5\s*ml|mg/ml|mg|g|mcg|%|ml)\b",
    re.IGNORECASE,
)

_INTENT_PATTERNS: tuple[tuple[FieldType, re.Pattern[str]], ...] = (
    (
        "max_daily_dose",
        re.compile(
            r"\bdosis\s+maxima\b|\bmaximo\s+(?:al\s+dia|diario|por\s+dia)\b|"
            r"\bcuanto\s+es\s+lo\s+maximo\b|\blimite\s+(?:maximo|diario)\b|"
            r"\bdosis\s+diaria\s+maxima\b|\bmaxima\s+diaria\b",
            re.IGNORECASE,
        ),
    ),
    (
        "active_ingredient",
        re.compile(
            r"\bprincipio\s+activo\b|\bingrediente\s+activo\b|\bque\s+contiene\b|"
            r"\bcomposicion\s+cualitativa\b|\bcomponente\s+activo\b",
            re.IGNORECASE,
        ),
    ),
    (
        "contraindications",
        re.compile(
            r"\bcontraindicacion(?:es)?\b|\bcontraindicado\b|"
            r"\bquien(?:es)?\s+no\s+(?:debe|pueden?)\s+(?:tomar|usar)\b|"
            r"\bcuando\s+no\s+(?:se\s+debe|debo)\s+(?:tomar|usar)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "pregnancy",
        re.compile(
            r"\bembaraz\w*\b|\bgestacion\w*\b|\blactancia\b|\bamamant\w*\b",
            re.IGNORECASE,
        ),
    ),
)

_COMPARISON_OR_MULTI_RE = re.compile(
    r"\bcompar\w*\b|\bdiferencia\w*\b|\bmejor\s+que\b|\bversus\b|\bvs\.?\b|"
    r"\binteraccion\w*\b|\befectos?\s+adversos?\b|\breaccion(?:es)?\s+adversas?\b",
    re.IGNORECASE,
)

# Card answers hold a single field, so a question that also asks how to take the medicine or
# what it is for would be answered only in part. Those go to RAG.
_UNCOVERED_REQUEST_RE = re.compile(
    r"\bposologia\b|\bintervalos?\b|\bfrecuencia\b|\bcada\s+cuant[oa]s?\b|\bcuantas\s+veces\b|"
    r"\bcomo\s+(?:(?:se|lo|la)\s+)?(?:debo\s+|debe\s+)?(?:tom|us|aplic|administr)\w*\b|"
    r"\b(?:modo|forma|via)\s+de\s+(?:uso|empleo|administracion)\b|"
    r"\bdosis\s+(?:recomendada|habitual|usual|minima)\b|"
    r"\bpara\s+que\s+(?:sirve|se\s+(?:usa|utiliza))\b|\bindicacion(?:es)?\b",
    re.IGNORECASE,
)

_PEDIATRIC_RE = re.compile(
    r"\bnin[oa]s?\b|\bbebes?\b|\bpediatric\w*\b|\blactantes?\b|\bmeses\b|\b\d+\s*kg\b|\bgotas?\b",
    re.IGNORECASE,
)

_ADULT_RE = re.compile(r"\badultos?\b|\badolescentes?\b", re.IGNORECASE)

_SECONDARY_HINT_TERMS: tuple[str, ...] = (
    "cafeina",
    "ibuprofeno",
    "paracetamol",
    "acido acetilsalicilico",
    "fenilefrina",
    "guaifenesina",
    "butilbromuro",
    "lidocaina",
    "dextran",
)


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFD", str(value).lower())
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped).strip()


def normalize_ingredient(value: str | None) -> str:
    norm = normalize_text(value)
    for alias, canonical in _INGREDIENT_SYNONYMS.items():
        if norm == alias:
            return canonical
    return norm


def normalize_strength(value: str | None) -> str:
    norm = normalize_text(value).replace(",", ".")
    match = _STRENGTH_RE.search(norm)
    if not match:
        return re.sub(r"\s+", "", norm)
    num = match.group(1)
    unit = re.sub(r"\s+", "", match.group(2).lower())
    # Strip trailing ".0" so "500.0mg" == "500mg"
    if "." in num:
        num = num.rstrip("0").rstrip(".")
    return f"{num}{unit}"


def normalize_formulation(value: str | None) -> str:
    norm = normalize_text(value)
    for canonical, pattern in _FORMULATION_PATTERNS:
        if pattern.search(norm):
            return canonical
    return norm


def slugify_product_key(display_name: str) -> str:
    norm = normalize_text(display_name)
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return slug[:120] or "medicamento"


def detect_allowlist_intent(question: str) -> FieldType | None:
    norm = normalize_text(question)
    if not norm or _COMPARISON_OR_MULTI_RE.search(norm) or _UNCOVERED_REQUEST_RE.search(norm):
        return None
    matched_intents = [intent for intent, pat in _INTENT_PATTERNS if pat.search(norm)]
    # Only route clean single-intent factual queries; multi-intent questions go to RAG.
    if len(matched_intents) != 1:
        return None
    return matched_intents[0]


def detect_query_population(question: str, intent: FieldType) -> PopulationScope | None:
    norm = normalize_text(question)
    if intent == "pregnancy":
        if "lactancia" in norm or "amamant" in norm:
            return "lactancia"
        return "embarazo"
    if _PEDIATRIC_RE.search(norm):
        return "pediatrico"
    if _ADULT_RE.search(norm):
        return "adultos"
    return None


def extract_query_strengths(question: str) -> list[str]:
    norm = normalize_text(question).replace(",", ".")
    strengths: list[str] = []
    for match in _STRENGTH_RE.finditer(norm):
        num = match.group(1)
        unit = re.sub(r"\s+", "", match.group(2).lower())
        if unit in ("ml",):
            # Avoid mistaking weight/volume context like "5 ml" alone unless paired as mg/ml
            continue
        if "." in num:
            num = num.rstrip("0").rstrip(".")
        key = f"{num}{unit}"
        if key not in strengths:
            strengths.append(key)
    return strengths


def extract_query_formulation(question: str) -> str | None:
    norm = normalize_text(question)
    for canonical, pattern in _FORMULATION_PATTERNS:
        if pattern.search(norm):
            return canonical
    return None


@dataclass(frozen=True)
class MedicineCardLookupResult:
    status: Literal["hit", "ambiguous", "missing_field", "not_eligible"]
    intent: FieldType | None = None
    card_id: int | None = None
    field_id: int | None = None
    display_name: str | None = None
    answer_text: str | None = None
    citations: list[Citation] = field(default_factory=list)
    ambiguous_candidates: list[str] = field(default_factory=list)
    lookup_ms: float = 0.0


def invalidate_medicine_cards_for_document(
    session: Session,
    *,
    collection: str,
    document_id: int | None = None,
    doc_hash: str | None = None,
) -> int:
    """Mark medicine cards and their fields stale inside the same tx as document replacement."""
    if document_id is None and not doc_hash:
        return 0

    clauses = ["collection = :collection", "status <> 'stale'"]
    params: dict[str, Any] = {
        "collection": collection,
        "now": datetime.now(timezone.utc),
    }
    if document_id is not None and doc_hash:
        clauses.append("(document_id = :document_id OR doc_hash = :doc_hash)")
        params["document_id"] = document_id
        params["doc_hash"] = doc_hash
    elif document_id is not None:
        clauses.append("document_id = :document_id")
        params["document_id"] = document_id
    else:
        clauses.append("doc_hash = :doc_hash")
        params["doc_hash"] = doc_hash

    where_sql = " AND ".join(clauses)
    card_ids = session.execute(
        text(
            f"""
            UPDATE rag.medicine_cards
            SET status = 'stale', updated_at = :now
            WHERE {where_sql}
            RETURNING id
            """
        ),
        params,
    ).scalars().all()

    if card_ids:
        session.execute(
            text(
                """
                UPDATE rag.medicine_card_fields
                SET status = 'stale', updated_at = :now
                WHERE card_id = ANY(CAST(:card_ids AS bigint[]))
                  AND status <> 'stale'
                """
            ),
            {"card_ids": list(card_ids), "now": params["now"]},
        )
    return len(card_ids)


class MedicineCardStore:
    """Persistence, review workflow, and chat fast-path lookup for structured medicine cards."""

    def __init__(
        self,
        db_engine: Engine,
        *,
        collection: str = "digemid",
        enabled: bool = True,
    ):
        self._engine = db_engine
        self._collection = collection
        self._enabled = enabled

    def list_cards(
        self,
        *,
        status: CardStatus | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["c.collection = :collection"]
        params: dict[str, Any] = {"collection": self._collection}
        if status:
            clauses.append("c.status = :status")
            params["status"] = status
        if search and search.strip():
            clauses.append(
                "(LOWER(c.display_name) LIKE :q OR LOWER(c.active_ingredient) LIKE :q OR LOWER(c.filename) LIKE :q)"
            )
            params["q"] = f"%{search.strip().lower()}%"

        where_sql = " AND ".join(clauses)
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT
                        c.id,
                        c.document_id,
                        c.doc_hash,
                        c.filename,
                        c.product_key,
                        c.display_name,
                        c.active_ingredient,
                        c.secondary_ingredients,
                        c.formulation,
                        c.strength,
                        c.is_combination,
                        c.status,
                        c.extractor_version,
                        c.reviewed_by,
                        c.reviewed_at,
                        c.created_at,
                        c.updated_at,
                        d.publication AS document_publication,
                        d.source_url,
                        COUNT(f.id) AS total_fields,
                        COUNT(f.id) FILTER (WHERE f.status = 'reviewed') AS reviewed_fields,
                        COUNT(f.id) FILTER (WHERE f.status = 'candidate') AS candidate_fields,
                        COUNT(f.id) FILTER (WHERE f.status = 'missing') AS missing_fields,
                        COUNT(f.id) FILTER (WHERE f.status = 'conflicting') AS conflicting_fields
                    FROM rag.medicine_cards c
                    JOIN rag.documents d ON d.id = c.document_id
                    LEFT JOIN rag.medicine_card_fields f ON f.card_id = c.id
                    WHERE {where_sql}
                    GROUP BY c.id, d.publication, d.source_url
                    ORDER BY
                        CASE c.status WHEN 'reviewed' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END,
                        c.display_name ASC
                    """
                ),
                params,
            ).mappings().all()

        return [self._serialize_card_summary(dict(r)) for r in rows]

    def get_card(self, card_id: int) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            card_row = conn.execute(
                text(
                    """
                    SELECT
                        c.*,
                        d.publication AS document_publication,
                        d.source_url
                    FROM rag.medicine_cards c
                    JOIN rag.documents d ON d.id = c.document_id
                    WHERE c.id = :card_id AND c.collection = :collection
                    """
                ),
                {"card_id": card_id, "collection": self._collection},
            ).mappings().first()
            if card_row is None:
                return None

            field_rows = conn.execute(
                text(
                    """
                    SELECT *
                    FROM rag.medicine_card_fields
                    WHERE card_id = :card_id
                    ORDER BY
                        CASE field_type
                            WHEN 'active_ingredient' THEN 1
                            WHEN 'max_daily_dose' THEN 2
                            WHEN 'dosage' THEN 3
                            WHEN 'contraindications' THEN 4
                            WHEN 'pregnancy' THEN 5
                            WHEN 'interactions' THEN 6
                            ELSE 7
                        END,
                        population ASC
                    """
                ),
                {"card_id": card_id},
            ).mappings().all()

        card = self._serialize_card_summary(dict(card_row))
        serialized_fields = [self._serialize_field(dict(f)) for f in field_rows]
        card["fields"] = serialized_fields
        card["counts"] = {
            "total": len(serialized_fields),
            "reviewed": sum(1 for f in serialized_fields if f["status"] == "reviewed"),
            "candidate": sum(1 for f in serialized_fields if f["status"] == "candidate"),
            "missing": sum(1 for f in serialized_fields if f["status"] == "missing"),
            "conflicting": sum(1 for f in serialized_fields if f["status"] == "conflicting"),
        }
        return card

    def upsert_extracted_card(
        self,
        *,
        document_id: int,
        doc_hash: str,
        filename: str,
        display_name: str,
        active_ingredient: str,
        secondary_ingredients: list[str],
        formulation: str,
        strength: str,
        is_combination: bool,
        extractor_version: str,
        fields: list[dict[str, Any]],
        auto_review: bool = False,
        reviewed_by: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        product_key = slugify_product_key(display_name)
        card_status: CardStatus = "reviewed" if auto_review else "draft"

        with self._engine.begin() as conn:
            card_id = conn.execute(
                text(
                    """
                    INSERT INTO rag.medicine_cards (
                        collection, document_id, doc_hash, filename, product_key,
                        display_name, active_ingredient, secondary_ingredients,
                        formulation, strength, is_combination, status,
                        extractor_version, reviewed_by, reviewed_at, created_at, updated_at
                    )
                    VALUES (
                        :collection, :document_id, :doc_hash, :filename, :product_key,
                        :display_name, :active_ingredient, CAST(:secondary_ingredients AS jsonb),
                        :formulation, :strength, :is_combination, :status,
                        :extractor_version, :reviewed_by, :reviewed_at, :now, :now
                    )
                    ON CONFLICT (collection, document_id) DO UPDATE SET
                        doc_hash = EXCLUDED.doc_hash,
                        filename = EXCLUDED.filename,
                        product_key = EXCLUDED.product_key,
                        display_name = EXCLUDED.display_name,
                        active_ingredient = EXCLUDED.active_ingredient,
                        secondary_ingredients = EXCLUDED.secondary_ingredients,
                        formulation = EXCLUDED.formulation,
                        strength = EXCLUDED.strength,
                        is_combination = EXCLUDED.is_combination,
                        status = EXCLUDED.status,
                        extractor_version = EXCLUDED.extractor_version,
                        reviewed_by = EXCLUDED.reviewed_by,
                        reviewed_at = EXCLUDED.reviewed_at,
                        updated_at = EXCLUDED.updated_at
                    RETURNING id
                    """
                ),
                {
                    "collection": self._collection,
                    "document_id": document_id,
                    "doc_hash": doc_hash,
                    "filename": filename,
                    "product_key": product_key,
                    "display_name": display_name.strip(),
                    "active_ingredient": active_ingredient.strip(),
                    "secondary_ingredients": json.dumps(secondary_ingredients, ensure_ascii=False),
                    "formulation": formulation.strip(),
                    "strength": strength.strip(),
                    "is_combination": bool(is_combination),
                    "status": card_status,
                    "extractor_version": extractor_version,
                    "reviewed_by": reviewed_by if auto_review else None,
                    "reviewed_at": now if auto_review else None,
                    "now": now,
                },
            ).scalar_one()

            # Replace previous fields for this card when re-extracting.
            conn.execute(
                text("DELETE FROM rag.medicine_card_fields WHERE card_id = :card_id"),
                {"card_id": card_id},
            )

            seen_keys: set[tuple[str, str]] = set()
            for item in fields:
                f_type = str(item["field_type"])
                pop = str(item.get("population") or "general")
                if (f_type, pop) in seen_keys:
                    continue
                seen_keys.add((f_type, pop))

                raw_status = str(item.get("status") or "candidate")
                effective_status = (
                    "reviewed"
                    if auto_review and raw_status == "candidate"
                    else raw_status
                )
                conn.execute(
                    text(
                        """
                        INSERT INTO rag.medicine_card_fields (
                            card_id, field_type, population, status,
                            value_text, numeric_value, unit, qualifier,
                            source_document_id, source_doc_hash, source_filename,
                            source_page, source_chunk_id, source_excerpt,
                            reviewer_note, reviewed_by, reviewed_at, created_at, updated_at
                        )
                        VALUES (
                            :card_id, :field_type, :population, :status,
                            :value_text, :numeric_value, :unit, :qualifier,
                            :source_document_id, :source_doc_hash, :source_filename,
                            :source_page, :source_chunk_id, :source_excerpt,
                            :reviewer_note, :reviewed_by, :reviewed_at, :now, :now
                        )
                        """
                    ),
                    {
                        "card_id": card_id,
                        "field_type": f_type,
                        "population": pop,
                        "status": effective_status,
                        "value_text": item.get("value_text"),
                        "numeric_value": item.get("numeric_value"),
                        "unit": item.get("unit"),
                        "qualifier": item.get("qualifier"),
                        "source_document_id": document_id,
                        "source_doc_hash": doc_hash,
                        "source_filename": filename,
                        "source_page": max(1, int(item.get("source_page") or 1)),
                        "source_chunk_id": item.get("source_chunk_id"),
                        "source_excerpt": (item.get("source_excerpt") or filename)[:1000],
                        "reviewer_note": item.get("reviewer_note"),
                        "reviewed_by": reviewed_by if effective_status == "reviewed" else None,
                        "reviewed_at": now if effective_status == "reviewed" else None,
                        "now": now,
                    },
                )

        result = self.get_card(int(card_id))
        assert result is not None
        return result

    def update_field(
        self,
        field_id: int,
        *,
        status: FieldStatus | None = None,
        value_text: str | None = None,
        numeric_value: float | None = None,
        unit: str | None = None,
        qualifier: str | None = None,
        source_page: int | None = None,
        reviewer_note: str | None = None,
        reviewed_by: str = "revisor",
    ) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc)
        with self._engine.begin() as conn:
            existing = conn.execute(
                text(
                    """
                    SELECT f.*, c.collection
                    FROM rag.medicine_card_fields f
                    JOIN rag.medicine_cards c ON c.id = f.card_id
                    WHERE f.id = :field_id AND c.collection = :collection
                    """
                ),
                {"field_id": field_id, "collection": self._collection},
            ).mappings().first()
            if existing is None:
                return None

            new_status = status or existing["status"]
            conn.execute(
                text(
                    """
                    UPDATE rag.medicine_card_fields
                    SET
                        status = :status,
                        value_text = :value_text,
                        numeric_value = :numeric_value,
                        unit = :unit,
                        qualifier = :qualifier,
                        source_page = :source_page,
                        reviewer_note = :reviewer_note,
                        reviewed_by = CASE WHEN :status = 'reviewed' THEN :reviewed_by ELSE reviewed_by END,
                        reviewed_at = CASE WHEN :status = 'reviewed' THEN :now ELSE reviewed_at END,
                        updated_at = :now
                    WHERE id = :field_id
                    """
                ),
                {
                    "field_id": field_id,
                    "status": new_status,
                    "value_text": value_text if value_text is not None else existing["value_text"],
                    "numeric_value": numeric_value if numeric_value is not None else existing["numeric_value"],
                    "unit": unit if unit is not None else existing["unit"],
                    "qualifier": qualifier if qualifier is not None else existing["qualifier"],
                    "source_page": source_page if source_page is not None else existing["source_page"],
                    "reviewer_note": reviewer_note if reviewer_note is not None else existing["reviewer_note"],
                    "reviewed_by": reviewed_by,
                    "now": now,
                },
            )

            self._sync_card_status(conn, int(existing["card_id"]), reviewed_by=reviewed_by, now=now)
            updated = conn.execute(
                text("SELECT * FROM rag.medicine_card_fields WHERE id = :field_id"),
                {"field_id": field_id},
            ).mappings().one()

        return self._serialize_field(dict(updated))

    def approve_all_candidates(
        self,
        card_id: int,
        *,
        reviewed_by: str = "revisor",
    ) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc)
        with self._engine.begin() as conn:
            exists = conn.execute(
                text(
                    """
                    SELECT id FROM rag.medicine_cards
                    WHERE id = :card_id AND collection = :collection
                    """
                ),
                {"card_id": card_id, "collection": self._collection},
            ).scalar_one_or_none()
            if exists is None:
                return None

            conn.execute(
                text(
                    """
                    UPDATE rag.medicine_card_fields
                    SET status = 'reviewed',
                        reviewed_by = :reviewed_by,
                        reviewed_at = :now,
                        updated_at = :now
                    WHERE card_id = :card_id
                      AND status = 'candidate'
                    """
                ),
                {"card_id": card_id, "reviewed_by": reviewed_by, "now": now},
            )
            self._sync_card_status(conn, card_id, reviewed_by=reviewed_by, now=now)

        return self.get_card(card_id)

    def _sync_card_status(self, conn: Any, card_id: int, *, reviewed_by: str, now: datetime) -> None:
        reviewed_count = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM rag.medicine_card_fields
                WHERE card_id = :card_id AND status = 'reviewed'
                """
            ),
            {"card_id": card_id},
        ).scalar_one()
        stale_count = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM rag.medicine_card_fields
                WHERE card_id = :card_id AND status = 'stale'
                """
            ),
            {"card_id": card_id},
        ).scalar_one()

        if stale_count > 0 and reviewed_count == 0:
            next_status = "stale"
        elif reviewed_count > 0:
            next_status = "reviewed"
        else:
            next_status = "draft"

        conn.execute(
            text(
                """
                UPDATE rag.medicine_cards
                SET status = :status,
                    reviewed_by = CASE WHEN :status = 'reviewed' THEN :reviewed_by ELSE reviewed_by END,
                    reviewed_at = CASE WHEN :status = 'reviewed' THEN :now ELSE reviewed_at END,
                    updated_at = :now
                WHERE id = :card_id
                """
            ),
            {"card_id": card_id, "status": next_status, "reviewed_by": reviewed_by, "now": now},
        )

    def lookup_for_chat(
        self,
        question: str,
        *,
        history: str = "",
        safety_level: str = "normal",
    ) -> MedicineCardLookupResult:
        """Resolve standalone allowlisted exact-fact questions against reviewed published cards."""
        t0 = time.perf_counter()
        if not self._enabled or safety_level == "urgent" or history.strip():
            return MedicineCardLookupResult(status="not_eligible")

        intent = detect_allowlist_intent(question)
        if intent is None:
            return MedicineCardLookupResult(status="not_eligible")

        try:
            live_cards = self._load_live_reviewed_cards()
        except Exception:
            logger.warning("Medicine card lookup failed; falling back to RAG", exc_info=True)
            return MedicineCardLookupResult(status="not_eligible")

        if not live_cards:
            return MedicineCardLookupResult(status="not_eligible", intent=intent)

        matches = _resolve_matching_cards(question, live_cards)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if not matches:
            return MedicineCardLookupResult(
                status="not_eligible",
                intent=intent,
                lookup_ms=elapsed_ms,
            )

        if len(matches) > 1:
            names = [str(c["display_name"]) for c in matches[:5]]
            options_md = "\n".join(f"- **{name}**" for name in names)
            clarification = (
                "Encontré más de una presentación verificada en DIGEMID que coincide con tu consulta:\n\n"
                f"{options_md}\n\n"
                "Por favor indica la concentración o forma farmacéutica exacta (por ejemplo, tableta de 500 mg o solución oral) "
                "para darte el dato exacto y su página oficial sin mezclar presentaciones."
            )
            return MedicineCardLookupResult(
                status="ambiguous",
                intent=intent,
                answer_text=clarification,
                ambiguous_candidates=names,
                lookup_ms=elapsed_ms,
            )

        card = matches[0]
        requested_pop = detect_query_population(question, intent)
        selected_field = self._select_reviewed_field(int(card["id"]), intent, requested_pop)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if selected_field is None:
            return MedicineCardLookupResult(
                status="missing_field",
                intent=intent,
                card_id=int(card["id"]),
                display_name=str(card["display_name"]),
                lookup_ms=elapsed_ms,
            )

        citation = _build_card_citation(card, selected_field)
        answer_text = _format_card_answer(card, selected_field, intent)
        return MedicineCardLookupResult(
            status="hit",
            intent=intent,
            card_id=int(card["id"]),
            field_id=int(selected_field["id"]),
            display_name=str(card["display_name"]),
            answer_text=answer_text,
            citations=[citation],
            lookup_ms=elapsed_ms,
        )

    def _load_live_reviewed_cards(self) -> list[dict[str, Any]]:
        """Only return reviewed cards whose backing rag.documents row is still published & same hash."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT
                        c.id,
                        c.document_id,
                        c.doc_hash,
                        c.filename,
                        c.product_key,
                        c.display_name,
                        c.active_ingredient,
                        c.secondary_ingredients,
                        c.formulation,
                        c.strength,
                        c.is_combination,
                        d.source_url
                    FROM rag.medicine_cards c
                    JOIN rag.documents d
                      ON d.id = c.document_id
                     AND d.doc_hash = c.doc_hash
                     AND d.collection = c.collection
                     AND d.publication = 'published'
                    WHERE c.collection = :collection
                      AND c.status = 'reviewed'
                    ORDER BY c.display_name ASC
                    """
                ),
                {"collection": self._collection},
            ).mappings().all()
        return [dict(r) for r in rows]

    def _select_reviewed_field(
        self,
        card_id: int,
        intent: FieldType,
        requested_pop: PopulationScope | None,
    ) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT *
                    FROM rag.medicine_card_fields
                    WHERE card_id = :card_id
                      AND field_type = :field_type
                      AND status = 'reviewed'
                    """
                ),
                {"card_id": card_id, "field_type": intent},
            ).mappings().all()

        if not rows:
            return None

        by_pop = {str(r["population"]): dict(r) for r in rows}

        # Strict pediatric safety: never serve an adult dose when the user explicitly asks about a child.
        if requested_pop == "pediatrico":
            return by_pop.get("pediatrico")

        if requested_pop and requested_pop in by_pop:
            return by_pop[requested_pop]

        if intent == "pregnancy":
            return by_pop.get("embarazo") or by_pop.get("general") or by_pop.get("lactancia")

        if intent == "max_daily_dose":
            return by_pop.get("adultos") or by_pop.get("general")

        return by_pop.get("general") or by_pop.get("adultos") or next(iter(by_pop.values()))

    @staticmethod
    def _serialize_card_summary(row: dict[str, Any]) -> dict[str, Any]:
        sec = row.get("secondary_ingredients") or []
        if isinstance(sec, str):
            sec = json.loads(sec)
        return {
            "id": int(row["id"]),
            "document_id": int(row["document_id"]),
            "doc_hash": str(row["doc_hash"]),
            "filename": str(row["filename"]),
            "product_key": str(row["product_key"]),
            "display_name": str(row["display_name"]),
            "active_ingredient": str(row["active_ingredient"]),
            "secondary_ingredients": list(sec),
            "formulation": str(row.get("formulation") or ""),
            "strength": str(row.get("strength") or ""),
            "is_combination": bool(row.get("is_combination", False)),
            "status": str(row["status"]),
            "extractor_version": str(row.get("extractor_version") or ""),
            "document_publication": str(row.get("document_publication") or "published"),
            "source_url": row.get("source_url"),
            "reviewed_by": row.get("reviewed_by"),
            "reviewed_at": row["reviewed_at"].isoformat() if row.get("reviewed_at") else None,
            "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
            "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
            "counts": {
                "total": int(row.get("total_fields", 0) or 0),
                "reviewed": int(row.get("reviewed_fields", 0) or 0),
                "candidate": int(row.get("candidate_fields", 0) or 0),
                "missing": int(row.get("missing_fields", 0) or 0),
                "conflicting": int(row.get("conflicting_fields", 0) or 0),
            },
        }

    @staticmethod
    def _serialize_field(row: dict[str, Any]) -> dict[str, Any]:
        num_val = row.get("numeric_value")
        return {
            "id": int(row["id"]),
            "card_id": int(row["card_id"]),
            "field_type": str(row["field_type"]),
            "population": str(row["population"]),
            "status": str(row["status"]),
            "value_text": row.get("value_text"),
            "numeric_value": float(num_val) if num_val is not None else None,
            "unit": row.get("unit"),
            "qualifier": row.get("qualifier"),
            "source_document_id": int(row["source_document_id"]),
            "source_doc_hash": str(row["source_doc_hash"]),
            "source_filename": str(row["source_filename"]),
            "source_page": int(row["source_page"]),
            "source_chunk_id": row.get("source_chunk_id"),
            "source_excerpt": str(row["source_excerpt"]),
            "reviewer_note": row.get("reviewer_note"),
            "reviewed_by": row.get("reviewed_by"),
            "reviewed_at": row["reviewed_at"].isoformat() if row.get("reviewed_at") else None,
            "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
        }


def _resolve_matching_cards(question: str, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministically resolve product + presentation without cross-contaminating combos or strengths."""
    q_norm = normalize_text(question)
    # Apply synonym expansion onto normalized question text.
    q_expanded = q_norm
    for alias, canonical in _INGREDIENT_SYNONYMS.items():
        q_expanded = re.sub(rf"\b{re.escape(alias)}\b", canonical, q_expanded)

    q_strengths = extract_query_strengths(q_expanded)
    q_form = extract_query_formulation(q_expanded)

    # 1. Match active ingredient (using token boundary on primary active ingredient).
    ingredient_matches: list[dict[str, Any]] = []
    for card in cards:
        primary = normalize_ingredient(card.get("active_ingredient"))
        if not primary:
            continue
        # Match either full primary ingredient or its root word (e.g. "diclofenaco" for "diclofenaco sodico").
        primary_root = primary.split()[0]
        if re.search(rf"\b{re.escape(primary)}\b", q_expanded):
            ingredient_matches.append(card)
        elif len(primary_root) >= 5 and re.search(rf"\b{re.escape(primary_root)}\b", q_expanded):
            # If the user explicitly named a DIFFERENT salt (e.g. "dietilamina" vs "sodico"), don't match.
            other_tokens = [tok for tok in primary.split()[1:] if len(tok) >= 4]
            if not other_tokens or all(tok not in q_expanded for tok in ("sodico", "dietilamina", "epolamina")) or any(
                tok in q_expanded for tok in other_tokens
            ):
                ingredient_matches.append(card)

    if not ingredient_matches:
        return []

    # 2. Enforce combination vs single-ingredient isolation.
    mentioned_secondaries = [
        term for term in _SECONDARY_HINT_TERMS if re.search(rf"\b{re.escape(term)}\b", q_expanded)
    ]
    if len(mentioned_secondaries) >= 2:
        combo_matches = [
            c
            for c in ingredient_matches
            if c.get("is_combination")
            and all(
                term in normalize_text(
                    " ".join(
                        [
                            str(c.get("active_ingredient") or ""),
                            *(str(s) for s in (c.get("secondary_ingredients") or [])),
                            str(c.get("display_name") or ""),
                        ]
                    )
                )
                for term in mentioned_secondaries
            )
        ]
        if combo_matches:
            ingredient_matches = combo_matches
    else:
        single_matches = [c for c in ingredient_matches if not c.get("is_combination")]
        if single_matches:
            ingredient_matches = single_matches

    # 3. Narrow by explicit strength if user specified one (e.g. "500 mg" or "100 mg/ml").
    if q_strengths:
        strength_matches = []
        for card in ingredient_matches:
            card_strength = normalize_strength(card.get("strength"))
            card_name_norm = normalize_text(card.get("display_name")).replace(",", ".")
            if any(
                s == card_strength
                or s in card_strength
                or s in re.sub(r"\s+", "", card_name_norm)
                for s in q_strengths
            ):
                strength_matches.append(card)
        if strength_matches:
            ingredient_matches = strength_matches
        else:
            # User asked for a specific strength that is not among our reviewed cards -> fall back to RAG!
            return []

    # 4. Narrow by explicit formulation if user specified one (e.g. "tableta", "solucion oral", "gel").
    if q_form:
        form_matches = []
        for card in ingredient_matches:
            card_form = normalize_formulation(card.get("formulation") or card.get("display_name"))
            if q_form == card_form or q_form in card_form or card_form in q_form:
                form_matches.append(card)
        if form_matches:
            ingredient_matches = form_matches
        else:
            # User asked for a formulation not among our reviewed cards -> fall back to RAG!
            return []

    # 5. Narrow by explicit salt qualifier if present (e.g. "diclofenaco sodico" vs "diclofenaco dietilamina").
    if len(ingredient_matches) > 1:
        exact_primary = [
            c
            for c in ingredient_matches
            if re.search(rf"\b{re.escape(normalize_ingredient(c.get('active_ingredient')))}\b", q_expanded)
        ]
        if len(exact_primary) == 1:
            return exact_primary

    return ingredient_matches


def _build_card_citation(card: dict[str, Any], field_row: dict[str, Any]) -> Citation:
    excerpt = str(field_row["source_excerpt"]).strip()[:950] or str(card["display_name"])
    page = max(1, int(field_row["source_page"]))
    chunk_id = str(field_row.get("source_chunk_id") or f"card-{card['id']}-field-{field_row['id']}")
    return Citation(
        id=f"S1:{field_row['source_doc_hash']}:{page}",
        label="S1",
        source=CitationSource(
            document_id=str(field_row["source_document_id"]),
            document_version=str(field_row["source_doc_hash"]),
            chunk_id=chunk_id,
            filename=str(field_row["source_filename"]),
            url=card.get("source_url"),
        ),
        location=CitationLocation(
            page=page,
            page_label=str(page),
            total_pages=None,
            start_index=0,
            end_index=len(excerpt),
        ),
        excerpt=excerpt,
    )


def _format_card_answer(
    card: dict[str, Any],
    field_row: dict[str, Any],
    intent: FieldType,
) -> str:
    intent_titles = {
        "active_ingredient": "Principio activo",
        "max_daily_dose": "Dosis máxima diaria",
        "contraindications": "Contraindicaciones",
        "pregnancy": "Embarazo y lactancia",
        "interactions": "Interacciones",
        "dosage": "Posología",
    }
    pop_labels = {
        "adultos": "adultos",
        "pediatrico": "población pediátrica",
        "embarazo": "embarazo",
        "lactancia": "lactancia",
        "adulto_mayor": "adultos mayores",
        "general": "general",
    }
    title = intent_titles.get(intent, intent)
    pop = str(field_row.get("population") or "general")
    pop_suffix = f" ({pop_labels[pop]})" if pop in pop_labels and pop != "general" else ""
    value = str(field_row.get("value_text") or "").strip()
    unit = str(field_row.get("unit") or "").strip()
    qualifier = str(field_row.get("qualifier") or "").strip()

    value_display = value
    has_embedded_unit = bool(
        re.search(r"\b(?:mg|g|ml|mcg|gotas|tabletas|capsulas)\b|/d[ií]a|\b24\s*horas?\b", value, re.IGNORECASE)
    )
    if unit and not has_embedded_unit and unit.lower() not in value.lower():
        value_display = f"{value} {unit}".strip()

    lines = [
        f"**{card['display_name']} — {title}{pop_suffix}:**",
        f"{value_display} [S1]",
    ]
    if qualifier:
        lines.append(f"\n**Consideraciones y límites:** {qualifier} [S1]")
    return "\n".join(lines)
