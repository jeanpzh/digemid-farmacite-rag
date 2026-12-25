"""Side-by-side cited medicine comparison service with per-product evidence budgets (#6)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.schemas.chat_events import (
    Citation,
    CitationLocation,
    CitationSource,
    ComparedProduct,
    ComparisonCell,
    ComparisonReady,
    ComparisonRow,
    ModelUsage,
)
from app.services.medicine_card_extractor import (
    ExtractedFieldCandidate,
    _anchor_field_to_chunk,
    _select_extraction_chunks,
    is_value_in_document,
)
from app.services.medicine_card_store import (
    MedicineCardStore,
    _resolve_matching_cards,
    contains_strength,
    extract_query_formulation,
    extract_query_strengths,
    format_value_with_unit,
    normalize_formulation,
    normalize_ingredient,
    normalize_strength,
    normalize_text,
)
from app.services.turn_metrics import (
    current_clock,
    extract_token_usage,
    infer_model_identity,
)

logger = logging.getLogger(__name__)

COMPARISON_ROW_SPECS: tuple[tuple[str, str], ...] = (
    ("active_ingredient", "Principio activo"),
    ("strength_and_form", "Concentración y forma"),
    ("max_daily_dose", "Dosis máxima diaria"),
    ("contraindications", "Contraindicaciones"),
    ("pregnancy", "Embarazo y lactancia"),
    ("interactions", "Interacciones relevantes"),
)

_COMPARISON_TRIGGER_RE = re.compile(
    r"\bcompar\w*\b|\bdiferencias?\s+entre\b|\bvs\.?\b|\bversus\b|"
    r"\bfrente\s+a\b|\bentre\s+.+\s+(?:y|e)\s+.+\b",
    re.IGNORECASE,
)

_POSITIONAL_FIRST_RE = re.compile(r"\bel\s+primero\b|\bla\s+primera\b|\bprimer\s+medicamento\b", re.IGNORECASE)
_POSITIONAL_SECOND_RE = re.compile(r"\bel\s+segundo\b|\bla\s+segunda\b|\bsegundo\s+medicamento\b", re.IGNORECASE)
_POSITIONAL_BOTH_RE = re.compile(r"\bambos\b|\blos\s+dos\b", re.IGNORECASE)

_LEGAL_PREFIXES = ("ley-", "ds-", "rm-")

_EXTRACT_COMPARISON_PROMPT = """Eres un extractor clínico regulatorio de DIGEMID (Perú).
Extrae hechos concisos y verificables de UN SOLO medicamento a partir de los fragmentos numerados por página [Pág. N].

REGLAS ESTRICTAS:
1. Usa EXCLUSIVAMENTE el texto proporcionado. NUNCA inventes dosis, contraindicaciones ni páginas.
2. Si un dato NO aparece en los fragmentos, devuelve status="unavailable", value="" y explica en reason por qué no está disponible (ej. "No indicado en los fragmentos revisados del inserto").
3. Conserva unidades exactas (mg/día, g/día, mg/kg/día) y calificadores críticos (peso, edad, trimestre).
4. Indica el número de página exacto (source_page >= 1) y copia un fragmento breve literal (source_excerpt) que respalde cada valor.
5. Responde únicamente en español claro y conciso."""


class ExtractedComparisonCell(BaseModel):
    status: Literal["cited", "unavailable"] = "cited"
    value: str = Field(default="", description="Valor conciso del campo en español.")
    qualifier: str | None = Field(default=None, description="Calificador clínico o límite relevante.")
    source_page: int = Field(default=1, ge=1, description="Página 1-based exacta del inserto.")
    source_excerpt: str = Field(default="", description="Cita textual literal breve de la página.")
    reason: str | None = Field(default=None, description="Motivo explícito si status='unavailable'.")


class SingleProductComparisonFields(BaseModel):
    display_name: str = Field(description="Nombre claro de la presentación del medicamento.")
    active_ingredient_name: str = Field(description="Principio activo en minúsculas.")
    formulation: str = Field(default="", description="Forma farmacéutica (tableta, gel, solución oral, etc.).")
    strength: str = Field(default="", description="Concentración exacta (ej. 500 mg, 220 mg, 1%).")
    active_ingredient: ExtractedComparisonCell
    strength_and_form: ExtractedComparisonCell
    max_daily_dose: ExtractedComparisonCell
    contraindications: ExtractedComparisonCell
    pregnancy: ExtractedComparisonCell
    interactions: ExtractedComparisonCell


@dataclass(frozen=True)
class ParsedComparisonQuery:
    left_query: str
    right_query: str
    population_focus: Literal["general", "adultos", "pediatrico", "embarazo"]


@dataclass(frozen=True)
class ComparisonResult:
    comparison: ComparisonReady
    citations: list[Citation]
    summary_markdown: str


def _clean_product_phrase(phrase: str) -> str:
    text_clean = phrase.strip(" ?¿¡!.,;:")
    # Remove leading Spanish comparison/question boilerplate.
    text_clean = re.sub(
        r"^(?:por\s+favor\s+)?(?:compara(?:r|me)?|diferencias?\s+entre|entre|cual\s+es\s+(?:la\s+diferencia|mejor)\s+entre|que\s+diferencia\s+hay\s+entre|que\s+conviene\s+mas\s+entre)\s+",
        "",
        text_clean,
        flags=re.IGNORECASE,
    )
    # Remove trailing clinical-question clauses that are not part of the medicine name.
    text_clean = re.sub(
        r"(?:,|\s+)(?:en\s+(?:el\s+)?embarazo|en\s+lactancia|en\s+nin[oa]s|para\s+nin[oa]s|en\s+adultos|en\s+dosis\s+maxima|respecto\s+a.*|cual\s+.*|que\s+.*)$",
        "",
        text_clean,
        flags=re.IGNORECASE,
    )
    text_clean = re.sub(r"^(?:el|la|los|las|de|del)\s+", "", text_clean, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text_clean).strip(" ?¿¡!.,;:")


def _extract_previous_pair_from_history(history: str) -> tuple[str, str] | None:
    if not history.strip():
        return None
    # Prefer our own canonical assistant comparison header in history.
    matches = re.findall(
        r"Comparaci[oó]n(?:\s+verificada)?:\s*\*\*(.+?)\*\*\s+vs\.?\s+\*\*(.+?)\*\*",
        history,
        flags=re.IGNORECASE,
    )
    if matches:
        left, right = matches[-1]
        return left.strip(), right.strip()

    # Fallback: scan prior user turns in history for an earlier comparison query.
    for line in reversed(history.splitlines()):
        if line.startswith("Usuario:"):
            user_text = line[len("Usuario:") :].strip()
            parsed = parse_comparison_request(user_text, history="")
            if parsed is not None:
                return parsed.left_query, parsed.right_query
    return None


def _detect_population_focus(question: str) -> Literal["general", "adultos", "pediatrico", "embarazo"]:
    norm = normalize_text(question)
    if re.search(r"\bembaraz\w*\b|\bgestacion\w*\b|\blactancia\b", norm):
        return "embarazo"
    if re.search(r"\bnin[oa]s?\b|\bbebes?\b|\bpediatric\w*\b|\bmeses\b|\bgotas?\b|\bsuspension\b", norm):
        return "pediatrico"
    if re.search(r"\badultos?\b", norm):
        return "adultos"
    return "general"


def parse_comparison_request(
    question: str,
    *,
    history: str = "",
) -> ParsedComparisonQuery | None:
    """Detect a side-by-side comparison question (including positional follow-ups)."""
    raw = question.strip()
    if not raw:
        return None
    norm = normalize_text(raw)
    pop_focus = _detect_population_focus(raw)

    # Handle positional references ("el primero", "el segundo", "ambos") using conversation history.
    has_first = bool(_POSITIONAL_FIRST_RE.search(norm))
    has_second = bool(_POSITIONAL_SECOND_RE.search(norm))
    has_both = bool(_POSITIONAL_BOTH_RE.search(norm))
    if (has_first or has_second or has_both) and history.strip():
        prev_pair = _extract_previous_pair_from_history(history)
        if prev_pair is not None:
            prev_left, prev_right = prev_pair
            if (has_first and has_second) or (has_both and _COMPARISON_TRIGGER_RE.search(norm)):
                return ParsedComparisonQuery(
                    left_query=prev_left,
                    right_query=prev_right,
                    population_focus=pop_focus,
                )
            # Substitute positional tokens and continue parsing (e.g. "Compara el primero con diclofenaco sódico gel").
            resolved_q = _POSITIONAL_FIRST_RE.sub(prev_left, raw)
            resolved_q = _POSITIONAL_SECOND_RE.sub(prev_right, resolved_q)
            raw = resolved_q
            norm = normalize_text(raw)

    if not _COMPARISON_TRIGGER_RE.search(norm):
        return None

    # 1. Explicit binary comparison separator ("vs", "versus", "frente a", "contra").
    sep_match = re.search(r"\s+(?:vs\.?|versus|frente\s+a|contra)\s+", raw, flags=re.IGNORECASE)
    if sep_match:
        left = _clean_product_phrase(raw[: sep_match.start()])
        right = _clean_product_phrase(raw[sep_match.end() :])
        if left and right:
            return ParsedComparisonQuery(left_query=left, right_query=right, population_focus=pop_focus)

    # 2. "entre <A> y/e <B>" (Spanish uses "e" before "ibuprofeno").
    entre_match = re.search(r"\bentre\s+(.+?)\s+(?:y|e)\s+(.+)", raw, flags=re.IGNORECASE)
    if entre_match:
        left = _clean_product_phrase(entre_match.group(1))
        right = _clean_product_phrase(entre_match.group(2))
        if left and right:
            return ParsedComparisonQuery(left_query=left, right_query=right, population_focus=pop_focus)

    # 3. "compara <A> con/y/e <B>" — protect "paracetamol con cafeína" by preferring " y " / " e " first.
    comp_body_match = re.search(r"\bcompar\w*\s+(.+)", raw, flags=re.IGNORECASE)
    if comp_body_match:
        body = comp_body_match.group(1)
        for pat in (r"\s+(?:y|e)\s+", r"\s+con\s+"):
            parts = re.split(pat, body, maxsplit=1, flags=re.IGNORECASE)
            if len(parts) == 2:
                left = _clean_product_phrase(parts[0])
                right = _clean_product_phrase(parts[1])
                if left and right:
                    return ParsedComparisonQuery(
                        left_query=left,
                        right_query=right,
                        population_focus=pop_focus,
                    )

    return None


def _parse_filename_profile(filename: str) -> dict[str, Any]:
    """Infer lightweight product identity from a DIGEMID PDF filename for uncarded docs."""
    stem = re.sub(r"\.pdf$", "", filename, flags=re.IGNORECASE)
    spaced = re.sub(r"[_\-]+", " ", stem)
    # Split CamelCase (TabletaRecubierta -> Tableta Recubierta) and digit boundaries (PARACETAMOL500 -> PARACETAMOL 500).
    spaced = re.sub(r"([a-záéíóúñ])([A-ZÁÉÍÓÚÑ])", r"\1 \2", spaced)
    spaced = re.sub(r"([A-Za-zÁÉÍÓÚÑáéíóúñ])(\d)", r"\1 \2", spaced)
    spaced = re.sub(r"(\d)([A-Za-zÁÉÍÓÚÑáéíóúñ])", r"\1 \2", spaced)
    spaced = re.sub(r"\s+", " ", spaced).strip()
    norm = normalize_text(spaced)
    form = normalize_formulation(norm)
    strengths = extract_query_strengths(norm)
    return {
        "display_name": spaced.title(),
        "norm": norm,
        "formulation": form,
        "strengths": strengths,
    }


def _match_published_documents(
    query: str,
    published_docs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deterministically match a medicine query to published DIGEMID medicine PDFs."""
    q_norm = normalize_text(query)
    q_norm = re.sub(r"\bacetaminofen\b|\bacetaminophen\b", "paracetamol", q_norm)
    q_norm = re.sub(r"\baspirina\b", "acido acetilsalicilico", q_norm)

    q_strengths = extract_query_strengths(q_norm)
    q_form = extract_query_formulation(q_norm)

    stop = {
        "tableta", "tabletas", "recubierta", "recubiertas", "capsula", "capsulas",
        "blanda", "blandas", "solucion", "suspension", "oral", "jarabe", "gel",
        "crema", "polvo", "parche", "gotas", "mg", "ml", "con", "para", "sin", "en",
        "adultos", "ninos", "pediatrico", "embarazo",
    }
    drug_tokens = [
        tok
        for tok in re.findall(r"[a-z]{4,}", q_norm)
        if tok not in stop
    ]
    if not drug_tokens:
        return []

    scored: list[tuple[int, dict[str, Any]]] = []
    for doc in published_docs:
        fname = str(doc["filename"])
        if fname.lower().startswith(_LEGAL_PREFIXES):
            continue
        prof = _parse_filename_profile(fname)
        doc_norm = prof["norm"]

        # Every core drug token (e.g. "naproxeno", "diclofenaco", "sodico", "fexofenadina") must appear.
        if not all(tok in doc_norm for tok in drug_tokens):
            continue

        # Avoid matching a multi-ingredient combo PDF when only 1 ingredient token was requested.
        is_combo_doc = (
            ("paracetamol" in doc_norm and any(x in doc_norm for x in ("cafeina", "ibuprofeno", "fenilefrina", "butilbromuro", "aas")))
            or ("dextrometorfano" in doc_norm and "guaifenesina" in doc_norm)
            or ("dobesilato" in doc_norm and "lidocaina" in doc_norm)
        )
        if len(drug_tokens) == 1 and is_combo_doc:
            continue

        score = 10
        if q_strengths:
            matched_strength = False
            for s in q_strengths:
                num_match = re.match(r"(\d+(?:\.\d+)?)", s)
                if contains_strength(doc_norm, s) or (
                    num_match and re.search(rf"\b{re.escape(num_match.group(1))}\b", doc_norm)
                ):
                    matched_strength = True
                    break
            if matched_strength:
                score += 5
            else:
                continue
        if q_form:
            doc_form = prof["formulation"]
            if q_form == doc_form or q_form in doc_form or doc_form in q_form:
                score += 4
            else:
                continue
        scored.append((score, {**doc, "_profile": prof}))

    if not scored:
        return []
    max_score = max(s for s, _ in scored)
    return [doc for s, doc in scored if s == max_score]


def validate_comparison_attribution(
    comparison: ComparisonReady,
    citations: list[Citation],
) -> tuple[ComparisonReady, list[Citation], int]:
    """Enforce that every left cell cites ONLY left.doc_hash and every right cell cites ONLY right.doc_hash."""
    by_label = {c.label: c for c in citations}
    violations = 0
    cleaned_rows: list[ComparisonRow] = []

    for row in comparison.rows:
        left_cell = row.left
        right_cell = row.right

        if left_cell.status == "cited" and left_cell.citation_label:
            cit = by_label.get(left_cell.citation_label)
            if cit is None or (comparison.left.doc_hash and cit.source.document_version != comparison.left.doc_hash):
                violations += 1
                left_cell = ComparisonCell(
                    status="unavailable",
                    reason="Cita descartada por no corresponder al documento de esta presentación.",
                )

        if right_cell.status == "cited" and right_cell.citation_label:
            cit = by_label.get(right_cell.citation_label)
            if cit is None or (comparison.right.doc_hash and cit.source.document_version != comparison.right.doc_hash):
                violations += 1
                right_cell = ComparisonCell(
                    status="unavailable",
                    reason="Cita descartada por no corresponder al documento de esta presentación.",
                )

        cleaned_rows.append(
            ComparisonRow(
                field_key=row.field_key,
                label=row.label,
                left=left_cell,
                right=right_cell,
            )
        )

    validated = comparison.model_copy(update={"rows": cleaned_rows})
    return validated, citations, violations


class MedicineComparisonService:
    """Resolves two DIGEMID presentations independently and produces a per-cell cited comparison."""

    def __init__(
        self,
        *,
        db_engine: Engine,
        card_store: MedicineCardStore,
        model: Any | None = None,
        collection: str = "digemid",
        enabled: bool = True,
    ):
        self._engine = db_engine
        self._card_store = card_store
        self._model = model
        self._collection = collection
        self._enabled = enabled
        self._structured_model: Any | None = None

    def _get_structured_model(self) -> Any:
        if self._model is None:
            raise RuntimeError("No LLM model configured for uncarded comparison extraction.")
        if self._structured_model is None:
            class_name = type(self._model).__name__
            if class_name == "ChatGroq":
                self._structured_model = self._model.with_structured_output(
                    SingleProductComparisonFields,
                    method="json_schema",
                    include_raw=True,
                    strict=True,
                )
            else:
                self._structured_model = self._model.with_structured_output(
                    SingleProductComparisonFields,
                    method="function_calling",
                    include_raw=True,
                )
        return self._structured_model

    def _load_published_documents(self) -> list[dict[str, Any]]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT id, doc_hash, filename, source_url
                    FROM rag.documents
                    WHERE collection = :collection
                      AND publication = 'published'
                      AND status = 'indexed'
                    ORDER BY filename ASC
                    """
                ),
                {"collection": self._collection},
            ).mappings().all()
        return [dict(r) for r in rows]

    def _load_document_chunks(self, doc_hash: str) -> list[dict[str, Any]]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT
                        langchain_id::text AS chunk_id,
                        content,
                        COALESCE(page, (langchain_metadata->>'page')::int, 0) + 1 AS page_1based,
                        COALESCE(start_index, (langchain_metadata->>'start_index')::int, 0) AS start_index
                    FROM rag.langchain_embeddings
                    WHERE collection = :collection
                      AND doc_hash = :doc_hash
                    ORDER BY page_1based ASC, start_index ASC
                    """
                ),
                {"collection": self._collection, "doc_hash": doc_hash},
            ).mappings().all()
        return [
            {
                "chunk_id": str(r["chunk_id"]),
                "content": str(r["content"]),
                "page": max(1, int(r["page_1based"])),
                "start_index": int(r["start_index"]),
            }
            for r in rows
            if str(r["content"]).strip()
        ]

    async def compare_from_question(
        self,
        question: str,
        *,
        history: str = "",
        safety_level: str = "normal",
    ) -> ComparisonResult | None:
        if not self._enabled or safety_level == "urgent":
            return None
        parsed = parse_comparison_request(question, history=history)
        if parsed is None:
            return None

        live_cards = await asyncio.to_thread(self._card_store._load_live_reviewed_cards)
        published_docs = await asyncio.to_thread(self._load_published_documents)

        left_data, right_data = await asyncio.gather(
            self._resolve_side(
                parsed.left_query,
                population_focus=parsed.population_focus,
                live_cards=live_cards,
                published_docs=published_docs,
            ),
            self._resolve_side(
                parsed.right_query,
                population_focus=parsed.population_focus,
                live_cards=live_cards,
                published_docs=published_docs,
            ),
        )
        return self._assemble_comparison(
            left_data,
            right_data,
            population_focus=parsed.population_focus,
        )

    async def compare_document_ids(
        self,
        left_document_id: int,
        right_document_id: int,
        *,
        population_focus: Literal["general", "adultos", "pediatrico", "embarazo"] = "general",
    ) -> ComparisonResult:
        live_cards = await asyncio.to_thread(self._card_store._load_live_reviewed_cards)
        published_docs = await asyncio.to_thread(self._load_published_documents)

        cards_by_doc = {int(c["document_id"]): c for c in live_cards}
        docs_by_id = {int(d["id"]): d for d in published_docs}

        async def _build_by_id(doc_id: int) -> dict[str, Any]:
            if doc_id in cards_by_doc:
                return await asyncio.to_thread(
                    self._build_side_from_card,
                    cards_by_doc[doc_id],
                    query=str(cards_by_doc[doc_id]["display_name"]),
                    population_focus=population_focus,
                )
            doc = docs_by_id.get(doc_id)
            if doc is None:
                return self._build_unresolved_side(f"Documento #{doc_id}")
            return await self._build_side_from_retrieval(
                doc,
                query=str(doc["filename"]),
                population_focus=population_focus,
            )

        left_data, right_data = await asyncio.gather(
            _build_by_id(left_document_id),
            _build_by_id(right_document_id),
        )
        return self._assemble_comparison(
            left_data,
            right_data,
            population_focus=population_focus,
        )

    async def _resolve_side(
        self,
        query: str,
        *,
        population_focus: Literal["general", "adultos", "pediatrico", "embarazo"],
        live_cards: list[dict[str, Any]],
        published_docs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        # 1. Try reviewed structured medicine cards first (#5).
        card_matches = _resolve_matching_cards(query, live_cards)
        if len(card_matches) > 1:
            # Disambiguate cleanly using explicit population focus if unambiguous.
            if population_focus == "pediatrico":
                ped_cards = [
                    c for c in card_matches
                    if c.get("formulation") in ("solucion oral", "suspension oral", "jarabe")
                ]
                if len(ped_cards) == 1:
                    card_matches = ped_cards
            elif population_focus == "adultos":
                adult_cards = [
                    c for c in card_matches
                    if c.get("formulation") in ("tableta", "tableta recubierta", "capsula", "capsula blanda")
                ]
                if len(adult_cards) == 1:
                    card_matches = adult_cards

        if len(card_matches) == 1:
            return await asyncio.to_thread(
                self._build_side_from_card,
                card_matches[0],
                query=query,
                population_focus=population_focus,
            )

        if len(card_matches) > 1:
            return {
                "product": ComparedProduct(
                    query=query,
                    display_name=query,
                    source_mode="ambiguous",
                    ambiguity_options=[str(c["display_name"]) for c in card_matches[:5]],
                ),
                "cells": {},
            }

        # 2. Fall back to published DIGEMID document resolution + fixed-budget per-product retrieval.
        doc_matches = _match_published_documents(query, published_docs)
        if not doc_matches:
            return self._build_unresolved_side(query)
        if len(doc_matches) > 1:
            return {
                "product": ComparedProduct(
                    query=query,
                    display_name=query,
                    source_mode="ambiguous",
                    ambiguity_options=[str(d["filename"]) for d in doc_matches[:5]],
                ),
                "cells": {},
            }

        return await self._build_side_from_retrieval(
            doc_matches[0],
            query=query,
            population_focus=population_focus,
        )

    def _build_side_from_card(
        self,
        card: dict[str, Any],
        *,
        query: str,
        population_focus: Literal["general", "adultos", "pediatrico", "embarazo"],
    ) -> dict[str, Any]:
        detail = self._card_store.get_card(int(card["id"]))
        fields = detail.get("fields", []) if detail else []
        reviewed_by_type: dict[str, list[dict[str, Any]]] = {}
        missing_by_type: dict[str, dict[str, Any]] = {}
        conflicting_by_type: dict[str, dict[str, Any]] = {}

        for f in fields:
            ft = str(f["field_type"])
            if f["status"] == "reviewed":
                reviewed_by_type.setdefault(ft, []).append(f)
            elif f["status"] == "missing":
                missing_by_type[ft] = f
            elif f["status"] == "conflicting":
                conflicting_by_type[ft] = f

        def _pick(ft: str) -> dict[str, Any] | None:
            opts = reviewed_by_type.get(ft, [])
            if not opts:
                return None
            by_pop = {str(o["population"]): o for o in opts}
            if ft == "max_daily_dose":
                if population_focus == "pediatrico":
                    return by_pop.get("pediatrico")
                if population_focus == "adultos":
                    return by_pop.get("adultos") or by_pop.get("general")
                return by_pop.get("adultos") or by_pop.get("pediatrico") or by_pop.get("general")
            if ft == "pregnancy":
                return by_pop.get("embarazo") or by_pop.get("general") or by_pop.get("lactancia")
            return by_pop.get("general") or opts[0]

        product = ComparedProduct(
            query=query,
            display_name=str(card["display_name"]),
            active_ingredient=str(card["active_ingredient"]),
            formulation=str(card.get("formulation") or ""),
            strength=str(card.get("strength") or ""),
            document_id=str(card["document_id"]),
            doc_hash=str(card["doc_hash"]),
            filename=str(card["filename"]),
            source_mode="medicine_card",
        )

        cells: dict[str, dict[str, Any]] = {}
        ai_field = _pick("active_ingredient")
        if ai_field is not None:
            ai_display = str(ai_field.get("value_text") or card["active_ingredient"]).strip()
            cells["active_ingredient"] = self._field_to_raw_cell(card, ai_field, value_override=ai_display)
            sf_value = " · ".join(
                p for p in (str(card.get("strength") or "").strip(), str(card.get("formulation") or "").strip()) if p
            ) or str(card["display_name"])
            cells["strength_and_form"] = self._field_to_raw_cell(card, ai_field, value_override=sf_value, qualifier_override=None)
        else:
            cells["active_ingredient"] = {"status": "unavailable", "reason": "Campo pendiente de verificación."}
            cells["strength_and_form"] = {"status": "unavailable", "reason": "Campo pendiente de verificación."}

        for ft in ("max_daily_dose", "contraindications", "pregnancy", "interactions"):
            picked = _pick(ft)
            if picked is not None:
                val = str(picked.get("value_text") or "").strip()
                unit = str(picked.get("unit") or "").strip()
                cells[ft] = self._field_to_raw_cell(card, picked, value_override=format_value_with_unit(val, unit))
            elif ft in conflicting_by_type:
                cells[ft] = {
                    "status": "conflicting",
                    "reason": str(conflicting_by_type[ft].get("qualifier") or "Valores en conflicto en el inserto; requiere revisión."),
                }
            elif ft == "max_daily_dose" and population_focus == "pediatrico":
                cells[ft] = {
                    "status": "unavailable",
                    "reason": "Sin dosis máxima pediátrica verificada para esta presentación (no se extrapola dosis de adultos).",
                }
            elif ft in missing_by_type:
                cells[ft] = {
                    "status": "unavailable",
                    "reason": str(missing_by_type[ft].get("qualifier") or "No especificado explícitamente en este inserto."),
                }
            else:
                cells[ft] = {
                    "status": "unavailable",
                    "reason": "Sin campo verificado disponible en la ficha oficial.",
                }

        return {"product": product, "cells": cells}

    @staticmethod
    def _field_to_raw_cell(
        card: dict[str, Any],
        field_row: dict[str, Any],
        *,
        value_override: str | None = None,
        qualifier_override: str | None = "__KEEP__",
    ) -> dict[str, Any]:
        qual = field_row.get("qualifier") if qualifier_override == "__KEEP__" else qualifier_override
        return {
            "status": "cited",
            "value": value_override if value_override is not None else str(field_row.get("value_text") or ""),
            "qualifier": (str(qual).strip() or None) if qual else None,
            "document_id": str(field_row["source_document_id"]),
            "doc_hash": str(field_row["source_doc_hash"]),
            "filename": str(field_row["source_filename"]),
            "source_url": card.get("source_url"),
            "source_page": max(1, int(field_row["source_page"])),
            "source_chunk_id": str(field_row.get("source_chunk_id") or f"card-{card['id']}-field-{field_row['id']}"),
            "source_excerpt": str(field_row["source_excerpt"])[:950],
        }

    async def _build_side_from_retrieval(
        self,
        doc: dict[str, Any],
        *,
        query: str,
        population_focus: Literal["general", "adultos", "pediatrico", "embarazo"],
    ) -> dict[str, Any]:
        """Fixed-budget per-product chunk retrieval + structured extraction for uncarded published PDFs."""
        all_chunks = await asyncio.to_thread(self._load_document_chunks, str(doc["doc_hash"]))
        if not all_chunks:
            return self._build_unresolved_side(query)

        # Fixed per-entity budget (~12k chars from this single PDF only; cannot crowd out the other product).
        selected = _select_extraction_chunks(all_chunks, max_chars=12_000)
        context_block = "\n\n".join(
            f"[Pág. {ch['page']} | chunk={ch['chunk_id']}]\n{ch['content']}"
            for ch in selected
        )
        pop_hint = {
            "pediatrico": "Prioriza dosis máxima pediátrica; si no hay dosis pediátrica, marca max_daily_dose como unavailable.",
            "adultos": "Prioriza dosis máxima para adultos.",
            "embarazo": "Incluye detalle claro de trimestres y lactancia en pregnancy.",
            "general": "Incluye población principal (adultos o pediátrica según corresponda al producto).",
        }[population_focus]
        prompt = (
            f"{_EXTRACT_COMPARISON_PROMPT}\n"
            f"Enfoque poblacional: {pop_hint}\n\n"
            f"Archivo fuente oficial: {doc['filename']}\n\n"
            f"FRAGMENTOS:\n{context_block}"
        )

        extracted: SingleProductComparisonFields | None = None
        for attempt in range(2):
            try:
                if attempt == 0:
                    resp = await self._get_structured_model().ainvoke(prompt)
                    raw_msg = None
                    parsed = resp
                    if isinstance(resp, dict) and "parsed" in resp and "raw" in resp:
                        raw_msg = resp.get("raw")
                        parsed = resp.get("parsed")
                    self._record_usage(raw_msg)
                    if parsed is None:
                        raise ValueError("Structured comparison output returned None")
                    extracted = (
                        parsed
                        if isinstance(parsed, SingleProductComparisonFields)
                        else SingleProductComparisonFields.model_validate(parsed)
                    )
                else:
                    schema_json = json.dumps(SingleProductComparisonFields.model_json_schema(), ensure_ascii=False)
                    raw_msg = await self._model.ainvoke(
                        f"{prompt}\n\nDEVUELVE ÚNICAMENTE JSON VÁLIDO sin markdown que cumpla:\n{schema_json}"
                    )
                    self._record_usage(raw_msg)
                    raw_text = str(getattr(raw_msg, "content", raw_msg)).strip()
                    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw_text, re.DOTALL)
                    if fenced:
                        raw_text = fenced.group(1)
                    else:
                        s_i, e_i = raw_text.find("{"), raw_text.rfind("}")
                        if s_i != -1 and e_i > s_i:
                            raw_text = raw_text[s_i : e_i + 1]
                    extracted = SingleProductComparisonFields.model_validate_json(raw_text)
                break
            except Exception as exc:
                logger.warning("Comparison extraction attempt %d failed for %s (%s)", attempt + 1, doc["filename"], exc)

        if extracted is None:
            return self._build_unresolved_side(query)

        product = ComparedProduct(
            query=query,
            display_name=extracted.display_name.strip() or str(doc["filename"]),
            active_ingredient=extracted.active_ingredient_name.strip().lower(),
            formulation=normalize_formulation(extracted.formulation) or extracted.formulation.strip().lower(),
            strength=extracted.strength.strip(),
            document_id=str(doc["id"]),
            doc_hash=str(doc["doc_hash"]),
            filename=str(doc["filename"]),
            source_mode="retrieval",
        )

        cells: dict[str, dict[str, Any]] = {}
        for field_key, _ in COMPARISON_ROW_SPECS:
            raw_cell: ExtractedComparisonCell = getattr(extracted, field_key)
            if raw_cell.status != "cited" or not raw_cell.value.strip():
                cells[field_key] = {
                    "status": "unavailable",
                    "reason": raw_cell.reason or "No especificado en los fragmentos recuperados del inserto.",
                }
                continue
            if not is_value_in_document(raw_cell.value, all_chunks):
                cells[field_key] = {
                    "status": "unavailable",
                    "reason": "El valor extraído no aparece en el inserto oficial; consulta el documento.",
                }
                continue

            page_num, chunk_id, excerpt = _anchor_field_to_chunk(
                ExtractedFieldCandidate(
                    field_type="active_ingredient",
                    population="general",
                    status="candidate",
                    value_text=raw_cell.value,
                    source_page=raw_cell.source_page,
                    source_excerpt=raw_cell.source_excerpt,
                ),
                all_chunks,
            )
            cells[field_key] = {
                "status": "cited",
                "value": raw_cell.value.strip(),
                "qualifier": (raw_cell.qualifier or "").strip() or None,
                "document_id": str(doc["id"]),
                "doc_hash": str(doc["doc_hash"]),
                "filename": str(doc["filename"]),
                "source_url": doc.get("source_url"),
                "source_page": page_num,
                "source_chunk_id": chunk_id or f"cmp-{doc['id']}-{field_key}",
                "source_excerpt": excerpt,
            }

        return {"product": product, "cells": cells}

    def _record_usage(self, raw_message: Any) -> None:
        clock = current_clock.get()
        if clock is None or self._model is None or raw_message is None:
            return
        provider, model_name = infer_model_identity(self._model)
        input_tokens, output_tokens = extract_token_usage(raw_message)
        clock.record_usage(
            ModelUsage(
                stage="answer",
                provider=provider,
                model=model_name,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        )

    @staticmethod
    def _build_unresolved_side(query: str) -> dict[str, Any]:
        return {
            "product": ComparedProduct(
                query=query,
                display_name=query,
                source_mode="unresolved",
            ),
            "cells": {},
        }

    def _assemble_comparison(
        self,
        left_data: dict[str, Any],
        right_data: dict[str, Any],
        *,
        population_focus: Literal["general", "adultos", "pediatrico", "embarazo"],
    ) -> ComparisonResult:
        left_product: ComparedProduct = left_data["product"]
        right_product: ComparedProduct = right_data["product"]

        citations: list[Citation] = []
        citation_index_by_key: dict[tuple[str, int, str], str] = {}

        def _register_citation(raw_cell: dict[str, Any]) -> str:
            key = (
                str(raw_cell["doc_hash"]),
                int(raw_cell["source_page"]),
                str(raw_cell["source_chunk_id"]),
            )
            existing = citation_index_by_key.get(key)
            if existing is not None:
                return existing
            label = f"S{len(citations) + 1}"
            excerpt = str(raw_cell["source_excerpt"]).strip()[:950] or str(raw_cell["filename"])
            citations.append(
                Citation(
                    id=f"{label}:{raw_cell['doc_hash']}:{raw_cell['source_page']}",
                    label=label,
                    source=CitationSource(
                        document_id=str(raw_cell["document_id"]),
                        document_version=str(raw_cell["doc_hash"]),
                        chunk_id=str(raw_cell["source_chunk_id"]),
                        filename=str(raw_cell["filename"]),
                        url=raw_cell.get("source_url"),
                    ),
                    location=CitationLocation(
                        page=int(raw_cell["source_page"]),
                        page_label=str(raw_cell["source_page"]),
                        total_pages=None,
                        start_index=0,
                        end_index=len(excerpt),
                    ),
                    excerpt=excerpt,
                )
            )
            citation_index_by_key[key] = label
            return label

        def _materialize_cell(product: ComparedProduct, raw_cell: dict[str, Any] | None) -> ComparisonCell:
            if product.source_mode == "unresolved":
                return ComparisonCell(
                    status="unavailable",
                    reason="Producto no encontrado en el corpus oficial DIGEMID publicado.",
                )
            if product.source_mode == "ambiguous":
                opts = ", ".join(product.ambiguity_options[:3])
                return ComparisonCell(
                    status="ambiguous",
                    reason=f"Presentación ambigua ({opts}). Especifica concentración o forma farmacéutica.",
                )
            if not raw_cell or raw_cell.get("status") != "cited":
                status = raw_cell.get("status") if raw_cell else "unavailable"
                if status not in ("unavailable", "ambiguous", "conflicting"):
                    status = "unavailable"
                return ComparisonCell(
                    status=status,
                    reason=(raw_cell or {}).get("reason") or "Sin dato explícito en el inserto oficial.",
                )
            label = _register_citation(raw_cell)
            return ComparisonCell(
                status="cited",
                value=str(raw_cell["value"]),
                qualifier=raw_cell.get("qualifier"),
                citation_label=label,
                source_page=int(raw_cell["source_page"]),
            )

        rows: list[ComparisonRow] = []
        for field_key, label in COMPARISON_ROW_SPECS:
            rows.append(
                ComparisonRow(
                    field_key=field_key,
                    label=label,
                    left=_materialize_cell(left_product, left_data["cells"].get(field_key)),
                    right=_materialize_cell(right_product, right_data["cells"].get(field_key)),
                )
            )

        has_missing_or_ambiguous = any(
            cell.status != "cited"
            for row in rows
            for cell in (row.left, row.right)
        )
        disclaimer = (
            "Las celdas marcadas como no disponibles o ambiguas indican ausencia de evidencia verificada o múltiples presentaciones; no implican ausencia de contraindicaciones ni riesgos."
            if has_missing_or_ambiguous
            else "Cada celda cita de forma independiente la página oficial DIGEMID de su presentación."
        )

        comparison = ComparisonReady(
            left=left_product,
            right=right_product,
            rows=rows,
            population_focus=population_focus,
            disclaimer=disclaimer,
        )
        validated, citations, _ = validate_comparison_attribution(comparison, citations)
        summary_md = _format_comparison_summary(validated)
        return ComparisonResult(
            comparison=validated,
            citations=citations,
            summary_markdown=summary_md,
        )


def _format_comparison_summary(comp: ComparisonReady) -> str:
    """Compact Markdown intro referencing both presentations cleanly for chat + follow-up history."""
    lines = [
        f"Comparación verificada: **{comp.left.display_name}** vs **{comp.right.display_name}**.",
    ]
    if comp.left.source_mode == "unresolved":
        lines.append(
            f"- **{comp.left.display_name}:** No se encontró un inserto oficial publicado en DIGEMID para este producto."
        )
    elif comp.left.source_mode == "ambiguous":
        lines.append(
            f"- **{comp.left.display_name}:** Presentación ambigua; especifica entre {', '.join(comp.left.ambiguity_options)}."
        )
    if comp.right.source_mode == "unresolved":
        lines.append(
            f"- **{comp.right.display_name}:** No se encontró un inserto oficial publicado en DIGEMID para este producto."
        )
    elif comp.right.source_mode == "ambiguous":
        lines.append(
            f"- **{comp.right.display_name}:** Presentación ambigua; especifica entre {', '.join(comp.right.ambiguity_options)}."
        )

    # Also include key cited highlights with [S#] markers so text-only consumers and follow-ups stay grounded.
    dose_row = next((r for r in comp.rows if r.field_key == "max_daily_dose"), None)
    if dose_row is not None and (dose_row.left.status == "cited" or dose_row.right.status == "cited"):
        parts: list[str] = []
        if dose_row.left.status == "cited":
            parts.append(f"**{comp.left.display_name}**: {dose_row.left.value} [{dose_row.left.citation_label}]")
        if dose_row.right.status == "cited":
            parts.append(f"**{comp.right.display_name}**: {dose_row.right.value} [{dose_row.right.citation_label}]")
        if parts:
            lines.append("Dosis máxima diaria: " + " · ".join(parts) + ".")

    if comp.population_focus == "embarazo":
        preg_row = next((r for r in comp.rows if r.field_key == "pregnancy"), None)
        if preg_row is not None:
            parts = []
            if preg_row.left.status == "cited":
                parts.append(f"**{comp.left.display_name}**: {preg_row.left.value} [{preg_row.left.citation_label}]")
            if preg_row.right.status == "cited":
                parts.append(f"**{comp.right.display_name}**: {preg_row.right.value} [{preg_row.right.citation_label}]")
            if parts:
                lines.append("Embarazo y lactancia: " + " · ".join(parts) + ".")

    return "\n\n".join(lines)
