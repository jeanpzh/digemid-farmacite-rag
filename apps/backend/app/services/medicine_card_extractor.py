"""Structured LLM extractor for per-medicine DIGEMID cards with page-grounded verification (#5)."""

from __future__ import annotations

import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.services.medicine_card_store import (
    MedicineCardStore,
    normalize_formulation,
    normalize_text,
)

logger = logging.getLogger(__name__)

EXTRACTOR_VERSION = "bedrock-medicine-card-v1"

_EXTRACT_SYSTEM_PROMPT = """Eres un extractor clínico regulatorio de fichas técnicas e insertos oficiales de DIGEMID (Perú).
Tu tarea es extraer hechos estructurados y verificables de UN SOLO medicamento y presentación a partir de los fragmentos numerados por página que se te entregan.

REGLAS ESTRICTAS:
1. NUNCA inventes datos, dosis, concentraciones ni páginas. Usa EXCLUSIVAMENTE el texto proporcionado.
2. Conserva la unidad exacta (mg/día, g/día, mg/kg/día, ml/toma, etc.) y TODOS los calificadores o advertencias clave (p. ej., peso mínimo, insuficiencia hepática, trimestre de embarazo, duración máxima).
3. Para cada campo extraído, cita el número de página exacto (entero >= 1, tomado de [Pág. N]) y copia un fragmento literal (source_excerpt) del texto de esa página que respalde el hecho.
4. Si el documento NO contiene evidencia para un campo (por ejemplo, no menciona dosis pediátrica o no indica dosis máxima diaria explícita), marca status="missing" con value_text="" y explica brevemente en qualifier qué faltó.
5. Si el documento presenta dos límites numéricos contradictorios para la misma población sin aclaración, marca status="conflicting" y describe ambos en qualifier.
6. Extrae SIEMPRE los siguientes tipos de campo cuando existan:
   - active_ingredient (population="general"): principio(s) activo(s), sal y concentración exacta por unidad o volumen. SIEMPRE incluye este campo.
   - max_daily_dose (population="adultos" y/o population="pediatrico"): dosis máxima diaria exacta con numeric_value, unit y qualifier. Si una dosis aplica solo a "adultos y adolescentes >= 12 o 14 años" y está contraindicada en niños menores, colócala en population="adultos" (con el calificador de edad) y NO la dupliques en population="pediatrico".
   - contraindications (population="general"): lista concisa de contraindicaciones principales del inserto.
   - pregnancy (population="embarazo"): recomendación y restricciones en embarazo (y lactancia si aplica en el mismo apartado, indicando trimestres).
   - interactions (population="general"): interacciones farmacológicas más relevantes del inserto.
7. Para productos combinados (ej. Paracetamol + Cafeína), coloca SOLO el primer principio activo en active_ingredient (ej. "paracetamol") y los demás en secondary_ingredients (ej. ["cafeína"]).
8. Responde únicamente en español claro y fiel al inserto."""


class ExtractedFieldCandidate(BaseModel):
    field_type: Literal[
        "active_ingredient",
        "max_daily_dose",
        "contraindications",
        "pregnancy",
        "interactions",
        "dosage",
    ]
    population: Literal[
        "general",
        "adultos",
        "pediatrico",
        "embarazo",
        "lactancia",
        "adulto_mayor",
    ] = "general"
    status: Literal["candidate", "missing", "conflicting"] = "candidate"
    value_text: str = Field(
        default="",
        description="Valor conciso y exacto del hecho clínico en español. Vacío si status='missing'.",
    )
    numeric_value: float | None = Field(
        default=None,
        description="Valor numérico principal si es una dosis máxima cuantificable (ej. 4000, 1200, 16).",
    )
    unit: str | None = Field(
        default=None,
        description="Unidad exacta de la dosis (ej. 'mg/día', 'g/día', 'mg/kg/día', 'tabletas/día').",
    )
    qualifier: str | None = Field(
        default=None,
        description="Condiciones, límites poblacionales, advertencias o notas críticas asociadas al valor.",
    )
    source_page: int = Field(
        default=1,
        ge=1,
        description="Número de página 1-based exacto del inserto donde aparece el respaldo.",
    )
    source_excerpt: str = Field(
        default="",
        description="Cita textual breve del inserto (1-3 oraciones) que respalda este campo.",
    )


class ExtractedMedicineCard(BaseModel):
    display_name: str = Field(
        description="Nombre claro de la presentación (ej. 'Paracetamol 500 mg Tableta', 'Ibuprofeno 100 mg/5 ml Suspensión oral')."
    )
    active_ingredient: str = Field(
        description="Principio activo principal en minúsculas (ej. 'paracetamol', 'ibuprofeno', 'diclofenaco sódico')."
    )
    secondary_ingredients: list[str] = Field(
        default_factory=list,
        description="Otros principios activos si es producto combinado; lista vacía si es monofármaco.",
    )
    formulation: str = Field(
        description="Forma farmacéutica normalizada (ej. 'tableta', 'solucion oral', 'suspension oral', 'gel', 'capsula blanda')."
    )
    strength: str = Field(
        description="Concentración exacta de la presentación (ej. '500 mg', '100 mg/ml', '100 mg/5 ml', '1%')."
    )
    is_combination: bool = Field(
        default=False,
        description="True solo si contiene 2 o más principios activos.",
    )
    fields: list[ExtractedFieldCandidate] = Field(
        default_factory=list,
        description="Lista de campos estructurados extraídos del inserto.",
    )


def _select_extraction_chunks(chunks: list[dict[str, Any]], *, max_chars: int = 16_000) -> list[dict[str, Any]]:
    """Select high-signal chunks (first pages + dosing/contraindications/pregnancy/interactions)."""
    if not chunks:
        return []
    priority_re = re.compile(
        r"principio\s+activo|composici[oó]n|posolog[ií]a|dosis\s+m[aá]xima|dosis\s+diaria|"
        r"contraindicaci[oó]n|embarazo|lactancia|interacci[oó]n|f[oó]rmula|administraci[oó]n|peso\s+corporal",
        re.IGNORECASE,
    )
    selected: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    budget = 0

    def _try_add(ch: dict[str, Any]) -> bool:
        nonlocal budget
        cid = str(ch["chunk_id"])
        if cid in used_ids:
            return False
        text_len = len(ch["content"]) + 40
        if budget + text_len > max_chars and selected:
            return False
        used_ids.add(cid)
        selected.append(ch)
        budget += text_len
        return True

    # Always include page 1 and 2 chunks first (composition, dosing tables, indications).
    for ch in chunks:
        if ch["page"] <= 2:
            _try_add(ch)

    # Next add all chunks matching clinical section keywords.
    for ch in chunks:
        if priority_re.search(ch["content"]):
            _try_add(ch)

    # Fill any remaining budget in document order.
    for ch in chunks:
        _try_add(ch)

    selected.sort(key=lambda c: (c["page"], c["start_index"]))
    return selected


def _anchor_field_to_chunk(
    field_item: ExtractedFieldCandidate,
    chunks: list[dict[str, Any]],
) -> tuple[int, str | None, str]:
    """Verify page provenance and anchor source_chunk_id + excerpt against real document chunks."""
    if not chunks:
        return max(1, field_item.source_page), None, field_item.source_excerpt or ""

    valid_pages = {int(c["page"]) for c in chunks}
    excerpt_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]{4,}", normalize_text(field_item.source_excerpt))
    }
    value_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]{4,}", normalize_text(field_item.value_text))
    }
    probe_tokens = excerpt_tokens or value_tokens

    def _score_chunk(ch: dict[str, Any]) -> tuple[int, int]:
        ch_norm = normalize_text(ch["content"])
        overlap = sum(1 for tok in probe_tokens if tok in ch_norm) if probe_tokens else 0
        page_bonus = 1 if int(ch["page"]) == field_item.source_page else 0
        return (overlap, page_bonus)

    same_page_chunks = [c for c in chunks if int(c["page"]) == field_item.source_page]
    best_same = max(same_page_chunks, key=_score_chunk) if same_page_chunks else None
    best_overall = max(chunks, key=_score_chunk)

    chosen = best_overall
    if best_same is not None:
        same_score = _score_chunk(best_same)[0]
        overall_score = _score_chunk(best_overall)[0]
        # Prefer the LLM-cited page unless another page has dramatically better lexical overlap.
        if same_score >= max(2, int(overall_score * 0.7)):
            chosen = best_same
    elif field_item.source_page not in valid_pages:
        chosen = best_overall

    # Users read the excerpt as a quote from the leaflet, so it must be one. When the model
    # paraphrased or invented it, show the real passage instead.
    excerpt = field_item.source_excerpt.strip()
    if len(excerpt) >= 20:
        quoted_in = [c for c in chunks if _words(excerpt) in _words(c["content"])]
        if quoted_in:
            chosen = next((c for c in quoted_in if int(c["page"]) == field_item.source_page), quoted_in[0])
            return int(chosen["page"]), str(chosen["chunk_id"]), excerpt[:950]
    return int(chosen["page"]), str(chosen["chunk_id"]), str(chosen["content"]).strip()[:950]


def _words(value: str) -> str:
    return f" {' '.join(re.findall(r'[a-z0-9]+', normalize_text(value)))} "


_AMOUNT_RE = re.compile(r"([1-9]\d{0,2}(?:[., ]\d{3})+(?!\d)|\d+(?:[.,]\d+)?)\s*(mg|mcg|g)(?![a-z])")
# "1 a 2 g" states 1 g and 2 g.
_AMOUNT_RANGE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:-|–|a|o|y)\s*(?=\d+(?:[.,]\d+)?\s*(mg|mcg|g)(?![a-z]))")
_MG_PER_UNIT = {"mcg": 0.001, "mg": 1.0, "g": 1000.0}


def _amounts_in_mg(value: str) -> set[float]:
    amounts: set[float] = set()
    for number, unit in _AMOUNT_RE.findall(_AMOUNT_RANGE_RE.sub(r"\1 \2 ; ", normalize_text(value))):
        is_thousands = re.fullmatch(r"[1-9]\d{0,2}(?:[., ]\d{3})+", number)
        plain = re.sub(r"[., ]", "", number) if is_thousands else number.replace(",", ".")
        amounts.add(round(float(plain) * _MG_PER_UNIT[unit], 4))
    return amounts


def is_value_in_document(value_text: str, chunks: list[dict[str, Any]]) -> bool:
    """Reject values the leaflet does not state: any absent amount, or text that shares few words with it."""
    document = " ".join(str(c["content"]) for c in chunks)
    amounts = _amounts_in_mg(value_text)
    if amounts:
        return amounts <= _amounts_in_mg(document)
    tokens = set(re.findall(r"[a-z]{4,}", normalize_text(value_text)))
    document_words = _words(document)
    return sum(tok in document_words for tok in tokens) * 2 >= len(tokens)


class MedicineCardExtractor:
    """Extracts typed medicine card candidates from published DIGEMID chunks via Bedrock."""

    def __init__(
        self,
        *,
        db_engine: Engine,
        model: Any,
        card_store: MedicineCardStore,
        collection: str = "digemid",
        extractor_version: str = EXTRACTOR_VERSION,
    ):
        self._engine = db_engine
        self._model = model
        self._card_store = card_store
        self._collection = collection
        self._extractor_version = extractor_version
        self._structured_model: Any | None = None

    def _get_structured_model(self) -> Any:
        if self._structured_model is None:
            class_name = type(self._model).__name__
            if class_name == "ChatGroq":
                self._structured_model = self._model.with_structured_output(
                    ExtractedMedicineCard,
                    method="json_schema",
                    include_raw=True,
                    strict=True,
                )
            else:
                self._structured_model = self._model.with_structured_output(
                    ExtractedMedicineCard,
                    method="function_calling",
                    include_raw=True,
                )
        return self._structured_model

    def _load_document_and_chunks(self, document_id: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        with self._engine.connect() as conn:
            doc = conn.execute(
                text(
                    """
                    SELECT id, doc_hash, filename, source_url, publication, status
                    FROM rag.documents
                    WHERE id = :doc_id AND collection = :collection
                    """
                ),
                {"doc_id": document_id, "collection": self._collection},
            ).mappings().first()
            if doc is None:
                raise LookupError(f"Document {document_id} not found in collection {self._collection}")
            if doc["publication"] != "published":
                raise ValueError("Solo se pueden extraer fichas desde documentos publicados.")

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
                {"collection": self._collection, "doc_hash": doc["doc_hash"]},
            ).mappings().all()

        chunks = [
            {
                "chunk_id": str(r["chunk_id"]),
                "content": str(r["content"]),
                "page": max(1, int(r["page_1based"])),
                "start_index": int(r["start_index"]),
            }
            for r in rows
            if str(r["content"]).strip()
        ]
        if not chunks:
            raise ValueError("El documento publicado no tiene fragmentos indexados.")
        return dict(doc), chunks

    async def extract_for_document(
        self,
        document_id: int,
        *,
        auto_review: bool = False,
        reviewed_by: str | None = None,
    ) -> dict[str, Any]:
        doc, all_chunks = self._load_document_and_chunks(document_id)
        selected = _select_extraction_chunks(all_chunks)
        context_block = "\n\n".join(
            f"[Pág. {ch['page']} | chunk={ch['chunk_id']}]\n{ch['content']}"
            for ch in selected
        )
        prompt = (
            f"{_EXTRACT_SYSTEM_PROMPT}\n\n"
            f"Archivo fuente oficial: {doc['filename']}\n\n"
            f"FRAGMENTOS DEL DOCUMENTO:\n{context_block}"
        )

        extracted: ExtractedMedicineCard | None = None
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                if attempt == 0:
                    response = await self._get_structured_model().ainvoke(prompt)
                    parsed = response
                    if isinstance(response, dict) and "parsed" in response and "raw" in response:
                        parsed = response.get("parsed")
                        if parsed is None:
                            raise ValueError(
                                f"Structured output returned None (parsing_error={response.get('parsing_error')})"
                            )
                    if parsed is None:
                        raise ValueError("Structured output returned None")
                    extracted = (
                        parsed
                        if isinstance(parsed, ExtractedMedicineCard)
                        else ExtractedMedicineCard.model_validate(parsed)
                    )
                else:
                    # Fallback to explicit JSON generation when Bedrock omits a tool_use block.
                    import json as _json

                    schema_json = _json.dumps(ExtractedMedicineCard.model_json_schema(), ensure_ascii=False)
                    json_prompt = (
                        f"{prompt}\n\n"
                        "DEVUELVE ÚNICAMENTE UN OBJETO JSON VÁLIDO (sin markdown ni texto adicional) "
                        f"que cumpla exactamente este JSON Schema:\n{schema_json}"
                    )
                    raw_msg = await self._model.ainvoke(json_prompt)
                    raw_text = str(getattr(raw_msg, "content", raw_msg)).strip()
                    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw_text, re.DOTALL)
                    if fenced:
                        raw_text = fenced.group(1)
                    else:
                        start = raw_text.find("{")
                        end = raw_text.rfind("}")
                        if start != -1 and end > start:
                            raw_text = raw_text[start : end + 1]
                    extracted = ExtractedMedicineCard.model_validate_json(raw_text)
                break
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "MedicineCardExtractor attempt %d failed for doc %d (%s)",
                    attempt + 1,
                    document_id,
                    exc,
                )
        if extracted is None:
            raise ValueError(f"No se pudo extraer la ficha estructurada: {last_error}")

        grounded_fields: list[dict[str, Any]] = []
        for candidate in extracted.fields:
            page_num, chunk_id, excerpt = _anchor_field_to_chunk(candidate, all_chunks)
            status = candidate.status
            if status == "candidate" and not candidate.value_text.strip():
                status = "missing"
            qualifier = (candidate.qualifier or "").strip()
            if status == "candidate" and not is_value_in_document(candidate.value_text, all_chunks):
                # "conflicting" keeps the value visible to the reviewer but out of one-click approval.
                status = "conflicting"
                qualifier = f"El valor extraído no aparece en el inserto; requiere revisión. {qualifier}".strip()
            grounded_fields.append(
                {
                    "field_type": candidate.field_type,
                    "population": candidate.population,
                    "status": status,
                    "value_text": candidate.value_text.strip() or None,
                    "numeric_value": candidate.numeric_value,
                    "unit": (candidate.unit or "").strip() or None,
                    "qualifier": qualifier or None,
                    "source_page": page_num,
                    "source_chunk_id": chunk_id,
                    "source_excerpt": excerpt,
                }
            )

        raw_primary = extracted.active_ingredient.strip().lower()
        secondary = [s.strip().lower() for s in extracted.secondary_ingredients if s.strip()]
        if "+" in raw_primary or " / " in raw_primary:
            parts = [p.strip() for p in re.split(r"\s*(?:\+|/)\s*", raw_primary) if p.strip()]
            if parts:
                raw_primary = parts[0]
                for extra in parts[1:]:
                    if extra not in secondary:
                        secondary.append(extra)

        if not any(f["field_type"] == "active_ingredient" and f.get("value_text") for f in grounded_fields):
            grounded_fields = [f for f in grounded_fields if f["field_type"] != "active_ingredient"]
            comp_value = (
                f"{extracted.display_name} ({raw_primary}"
                + (f" + {' + '.join(secondary)}" if secondary else "")
                + (f", {extracted.strength}" if extracted.strength else "")
                + ")"
            )
            page_num, chunk_id, excerpt = _anchor_field_to_chunk(
                ExtractedFieldCandidate(
                    field_type="active_ingredient",
                    population="general",
                    status="candidate",
                    value_text=comp_value,
                    source_page=1,
                    source_excerpt=raw_primary,
                ),
                all_chunks,
            )
            grounded_fields.insert(
                0,
                {
                    "field_type": "active_ingredient",
                    "population": "general",
                    "status": "candidate",
                    "value_text": comp_value,
                    "numeric_value": None,
                    "unit": None,
                    "qualifier": f"Presentación: {extracted.formulation} {extracted.strength}".strip(),
                    "source_page": page_num,
                    "source_chunk_id": chunk_id,
                    "source_excerpt": excerpt,
                },
            )

        is_combo = bool(extracted.is_combination or len(secondary) > 0)
        return self._card_store.upsert_extracted_card(
            document_id=int(doc["id"]),
            doc_hash=str(doc["doc_hash"]),
            filename=str(doc["filename"]),
            display_name=extracted.display_name.strip() or str(doc["filename"]),
            active_ingredient=raw_primary,
            secondary_ingredients=secondary,
            formulation=normalize_formulation(extracted.formulation) or extracted.formulation.strip().lower(),
            strength=extracted.strength.strip(),
            is_combination=is_combo,
            extractor_version=self._extractor_version,
            fields=grounded_fields,
            auto_review=auto_review,
            reviewed_by=reviewed_by,
        )
