"""Multimodal medicine box photo transcription (EXIF-stripped) + deterministic DIGEMID matching (#7)."""

from __future__ import annotations

import io
import json
import logging
import re
import time
from typing import Any, Literal

import boto3
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.schemas.chat_events import ModelUsage
from app.services.medicine_card_store import (
    MedicineCardStore,
    base_ingredient,
    contains_strength,
    extract_query_formulation,
    extract_query_strengths,
    normalize_formulation,
    normalize_ingredient,
    normalize_strength,
    normalize_text,
)
from app.services.medicine_comparison import _LEGAL_PREFIXES, _parse_filename_profile
from app.services.turn_metrics import estimate_cost_usd
from app.settings import settings

logger = logging.getLogger(__name__)

MAX_PHOTO_BYTES = 6 * 1024 * 1024  # 6 MB hard limit
MAX_IMAGE_EDGE = 1280
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}

# Common Peruvian OTC brand -> INN hints used strictly as matching signals (user still confirms!).
_PERU_BRAND_HINTS: dict[str, tuple[str, list[str]]] = {
    "panadol": ("paracetamol", []),
    "panadol extra": ("paracetamol", ["cafeina"]),
    "panadol antigripal": ("paracetamol", ["fenilefrina"]),
    "kitadol": ("paracetamol", []),
    "apronax": ("naproxeno", []),
    "advil": ("ibuprofeno", []),
    "doloral": ("ibuprofeno", []),
    "voltaren": ("diclofenaco", []),
    "doloflam": ("ibuprofeno", []),
    "gravol": ("dimenhidrinato", []),
    "allegra": ("fexofenadina", []),
    "mucosolvan": ("ambroxol", []),
    "bismutol": ("subsalicilato de bismuto", []),
    "canesten": ("clotrimazol", []),
    "lamisil": ("terbinafina", []),
    "aspirina": ("acido acetilsalicilico", []),
    "gaseovet": ("simeticona", []),
    "buscapina compositum": ("n-butilbromuro de hioscina", ["paracetamol"]),
}

_VISION_SYSTEM_PROMPT = """Eres un asistente de transcripción visual para empaques de medicamentos en Perú (DIGEMID).
Tu única tarea es transcribir fielmente el texto visible en la caja o etiqueta del medicamento.

REGLAS ESTRICTAS:
1. NUNCA adivines ni completes datos que no sean claramente legibles en la foto. Si la concentración está borrosa, tapada por reflejo o cortada, déjala vacía ("") y agrega "missing_strength" o "glare" / "partial_label" en quality_issues.
2. Si la imagen NO corresponde a un medicamento (o es ilegible), deja active_ingredient="" y marca quality_issues=["non_medicine_image"] y confidence="low".
3. Extrae brand_name (marca comercial si aparece), active_ingredient (principio activo principal en minúsculas), secondary_ingredients (otros principios activos si es producto combinado), strength (concentración exacta con unidad, ej. "500 mg", "100 mg/5 ml", "10 mg/g"), formulation (forma farmacéutica en español: tableta, tableta recubierta, cápsula blanda, solución oral, suspensión oral, jarabe, gel, crema, polvo), y registration_number (Registro Sanitario DIGEMID si aparece, ej. "EE-01234", "EN-04821").
4. Usa SIEMPRE la herramienta ExtractMedicinePackage para responder."""


class ExtractedMedicinePackage(BaseModel):
    brand_name: str = Field(default="", description="Marca comercial visible en la caja, o vacío.")
    active_ingredient: str = Field(
        default="",
        description="Principio activo principal visible en minúsculas, o vacío si no es legible.",
    )
    secondary_ingredients: list[str] = Field(
        default_factory=list,
        description="Otros principios activos visibles si es un producto combinado.",
    )
    strength: str = Field(
        default="",
        description="Concentración exacta visible con unidades (ej. '500 mg', '100 mg/5 ml'), o vacío si no se ve.",
    )
    formulation: str = Field(
        default="",
        description="Forma farmacéutica visible (tableta, tableta recubierta, suspensión oral, solución oral, gel, crema, cápsula blanda).",
    )
    registration_number: str = Field(
        default="",
        description="Número de Registro Sanitario DIGEMID visible (ej. 'EE-01234', 'EN-04821'), o vacío.",
    )
    quality_issues: list[
        Literal[
            "blur",
            "glare",
            "partial_label",
            "missing_strength",
            "back_side_only",
            "non_medicine_image",
        ]
    ] = Field(default_factory=list, description="Problemas de legibilidad detectados en la foto.")
    confidence: Literal["high", "medium", "low"] = Field(
        default="medium",
        description="Nivel de confianza en la transcripción visual.",
    )
    notes: str = Field(
        default="",
        description="Observación breve en español sobre qué se pudo leer y qué requiere confirmación.",
    )


class PackageCandidateMatch(BaseModel):
    document_id: int
    doc_hash: str
    filename: str
    display_name: str
    active_ingredient: str
    secondary_ingredients: list[str] = Field(default_factory=list)
    formulation: str = ""
    strength: str = ""
    is_combination: bool = False
    has_reviewed_card: bool = False
    score: float
    match_reasons: list[str] = Field(default_factory=list)


class PhotoIdentifyResponse(BaseModel):
    match_status: Literal["exact_candidate", "needs_confirmation", "not_in_corpus"]
    extracted: ExtractedMedicinePackage
    candidates: list[PackageCandidateMatch] = Field(default_factory=list)
    guidance: str
    metadata_stripped: bool = True
    retained: bool = False
    elapsed_ms: float
    estimated_cost_usd: float | None = None
    vision_model: str


def sanitize_photo_bytes(raw_bytes: bytes) -> tuple[bytes, int, int]:
    """Validate image bytes, strip all EXIF/GPS/XMP metadata, and resize oversized images."""
    if not raw_bytes:
        raise ValueError("La imagen está vacía.")
    if len(raw_bytes) > MAX_PHOTO_BYTES:
        raise ValueError("La imagen supera el límite máximo de 6 MB.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.verify()
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            rgb = img.convert("RGB")
            if max(rgb.size) > MAX_IMAGE_EDGE:
                rgb.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
            # Re-encode pixels into a clean JPEG without copying EXIF/info dicts.
            clean_img = Image.new("RGB", rgb.size)
            clean_img.paste(rgb)
            out = io.BytesIO()
            clean_img.save(out, format="JPEG", quality=88, optimize=True)
            return out.getvalue(), clean_img.size[0], clean_img.size[1]
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("El archivo no es una imagen válida (JPG, PNG o WEBP).") from exc


def _extract_registration_doc_hashes(
    db_engine: Engine,
    *,
    collection: str,
    registration_number: str,
) -> set[str]:
    cleaned = re.sub(r"[^A-Za-z0-9\-]", "", registration_number or "").strip()
    if len(cleaned) < 4:
        return set()
    try:
        with db_engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT DISTINCT e.doc_hash
                    FROM rag.langchain_embeddings e
                    JOIN rag.documents d
                      ON d.doc_hash = e.doc_hash
                     AND d.collection = e.collection
                     AND d.publication = 'published'
                    WHERE e.collection = :collection
                      AND e.content ILIKE :pattern
                    LIMIT 5
                    """
                ),
                {"collection": collection, "pattern": f"%{cleaned}%"},
            ).scalars().all()
        return {str(h) for h in rows}
    except Exception:
        return set()


def match_extracted_package(
    extracted: ExtractedMedicinePackage,
    *,
    catalog: list[dict[str, Any]],
    registration_doc_hashes: set[str] | None = None,
) -> tuple[Literal["exact_candidate", "needs_confirmation", "not_in_corpus"], list[PackageCandidateMatch], str]:
    """Deterministically rank published DIGEMID catalog presentations with strict uncertainty handling."""
    reg_hashes = registration_doc_hashes or set()

    if "non_medicine_image" in extracted.quality_issues:
        return (
            "not_in_corpus",
            [],
            "La imagen no parece mostrar un empaque de medicamento legible. Intenta tomar otra foto más clara de la cara frontal de la caja.",
        )

    # Resolve primary & secondary active ingredients (with Peruvian brand hints as fallback).
    primary_raw = normalize_ingredient(extracted.active_ingredient)
    secondaries = [normalize_ingredient(s) for s in extracted.secondary_ingredients if s.strip()]
    if "+" in primary_raw or "/" in primary_raw:
        parts = [normalize_ingredient(p) for p in re.split(r"\s*(?:\+|/)\s*", primary_raw) if p.strip()]
        if parts:
            primary_raw = parts[0]
            for extra in parts[1:]:
                if extra and extra not in secondaries:
                    secondaries.append(extra)

    brand_norm = normalize_text(extracted.brand_name)
    if not primary_raw and brand_norm:
        for brand_key, (inn, extra_inns) in _PERU_BRAND_HINTS.items():
            if brand_key in brand_norm:
                primary_raw = inn
                for e in extra_inns:
                    if e not in secondaries:
                        secondaries.append(e)
                break

    if not primary_raw and not reg_hashes:
        return (
            "not_in_corpus",
            [],
            "No se pudo leer el principio activo en la imagen. Corrige los campos manualmente o toma otra foto más nítida.",
        )

    q_strength = normalize_strength(extracted.strength) if extracted.strength.strip() else ""
    q_strength_num_match = re.match(r"(\d+(?:\.\d+)?)", q_strength) if q_strength else None
    q_strength_num = q_strength_num_match.group(1) if q_strength_num_match else ""
    q_form = normalize_formulation(extracted.formulation) if extracted.formulation.strip() else ""
    is_query_combo = len(secondaries) > 0

    scored: list[PackageCandidateMatch] = []
    primary_root = base_ingredient(primary_raw)

    for item in catalog:
        reasons: list[str] = []
        score = 0.0

        doc_hash = str(item["doc_hash"])
        if doc_hash in reg_hashes:
            score += 60.0
            reasons.append("Registro sanitario encontrado en el inserto")

        item_primary = normalize_ingredient(item.get("active_ingredient"))
        item_secs = [normalize_ingredient(s) for s in (item.get("secondary_ingredients") or [])]
        item_all_text = normalize_text(
            " ".join(
                [
                    str(item.get("display_name") or ""),
                    item_primary,
                    *item_secs,
                    str(item.get("filename") or ""),
                ]
            )
        )
        item_is_combo = bool(item.get("is_combination", False))

        # 1. Primary ingredient matching (required unless matched by exact registration number).
        ingredient_matched = False
        if primary_raw:
            if item_primary == primary_raw or re.search(rf"\b{re.escape(primary_raw)}\b", item_all_text):
                score += 45.0
                ingredient_matched = True
                reasons.append(f"Principio activo: {primary_raw}")
            elif primary_root and re.search(rf"\b{re.escape(primary_root)}\b", item_all_text):
                # Prevent cross-salt mismatch when the photo specifies a different salt (e.g. sodico vs dietilamina).
                photo_salt = [t for t in primary_raw.split()[1:] if t in ("sodico", "dietilamina", "epolamina")]
                if photo_salt and not any(s in item_all_text for s in photo_salt):
                    continue
                score += 36.0
                ingredient_matched = True
                reasons.append(f"Ingrediente base: {primary_root}")

        if not ingredient_matched and doc_hash not in reg_hashes:
            continue

        # 2. Strict combination vs single-ingredient isolation.
        if is_query_combo:
            if item_is_combo and all(sec in item_all_text for sec in secondaries):
                score += 22.0
                reasons.append("Combinación exacta de principios activos")
            elif not item_is_combo:
                score -= 25.0
            else:
                score -= 12.0
        else:
            if item_is_combo:
                # Penalize combination products when the photo shows a single-ingredient box.
                score -= 28.0
            else:
                score += 8.0

        # 3. Strength matching (distinguishes near-identical strengths like 40 mg vs 80 mg vs 240 mg).
        item_strength_raw = str(item.get("strength") or "")
        item_strength = normalize_strength(item_strength_raw) if item_strength_raw else ""
        if q_strength:
            if item_strength and q_strength == item_strength:
                score += 26.0
                reasons.append(f"Concentración exacta: {extracted.strength}")
            elif contains_strength(item_all_text, q_strength):
                score += 22.0
                reasons.append(f"Concentración: {extracted.strength}")
            elif q_strength_num and re.search(rf"\b{re.escape(q_strength_num)}\b", item_all_text):
                score += 18.0
                reasons.append(f"Concentración numérica: {q_strength_num}")
            elif item_strength or extract_query_strengths(item_all_text):
                # Explicit conflicting strength (e.g. photo says 80 mg, doc is 40 mg).
                score -= 20.0

        # 4. Pharmaceutical form matching.
        item_form = normalize_formulation(item.get("formulation") or item.get("display_name"))
        if q_form and item_form:
            if q_form == item_form:
                score += 16.0
                reasons.append(f"Forma: {item_form}")
            elif q_form in item_form or item_form in q_form:
                score += 11.0
                reasons.append(f"Forma compatible: {item_form}")
            else:
                score -= 10.0

        if item.get("has_reviewed_card"):
            score += 2.0

        if score >= 35.0:
            scored.append(
                PackageCandidateMatch(
                    document_id=int(item["document_id"]),
                    doc_hash=doc_hash,
                    filename=str(item["filename"]),
                    display_name=str(item["display_name"]),
                    active_ingredient=str(item.get("active_ingredient") or ""),
                    secondary_ingredients=list(item.get("secondary_ingredients") or []),
                    formulation=str(item.get("formulation") or ""),
                    strength=str(item.get("strength") or ""),
                    is_combination=item_is_combo,
                    has_reviewed_card=bool(item.get("has_reviewed_card", False)),
                    score=round(score, 1),
                    match_reasons=reasons,
                )
            )

    scored.sort(key=lambda c: (-c.score, c.display_name))
    top_candidates = scored[:3]

    if not top_candidates:
        label = extracted.active_ingredient or extracted.brand_name or "este producto"
        return (
            "not_in_corpus",
            [],
            f"No se encontró «{label}» en el catálogo oficial OTC publicado de DIGEMID. Verifica el principio activo o consulta en el catálogo de fuentes.",
        )

    top = top_candidates[0]
    second_score = top_candidates[1].score if len(top_candidates) > 1 else 0.0
    margin = top.score - second_score

    has_blocking_quality_issue = any(
        issue in extracted.quality_issues
        for issue in ("missing_strength", "partial_label", "back_side_only", "blur")
    )
    missing_strength = not q_strength

    # Require explicit disambiguation when strength is missing, label is partial, or top-2 are close.
    if (
        len(top_candidates) > 1
        and (missing_strength or has_blocking_quality_issue or margin < 12.0 or extracted.confidence == "low")
    ):
        return (
            "needs_confirmation",
            top_candidates,
            "Se encontraron varias presentaciones posibles o la concentración no es completamente legible. Selecciona la presentación exacta o corrige los campos antes de consultar.",
        )

    if top.score >= 70.0 and not has_blocking_quality_issue and extracted.confidence != "low":
        return (
            "exact_candidate",
            top_candidates,
            f"Candidato principal identificado: {top.display_name}. Confirma la presentación antes de consultar el inserto oficial.",
        )

    return (
        "needs_confirmation",
        top_candidates,
        "Revisa los datos leídos de la foto y confirma la presentación exacta antes de consultar el inserto oficial.",
    )


class MedicinePhotoService:
    """Identifies a medicine box photo via Bedrock Nova Lite vision + deterministic DIGEMID matching."""

    def __init__(
        self,
        *,
        db_engine: Engine,
        card_store: MedicineCardStore,
        collection: str = "digemid",
        vision_model_id: str | None = None,
        region_name: str | None = None,
        bedrock_client: Any | None = None,
    ):
        self._engine = db_engine
        self._card_store = card_store
        self._collection = collection
        self._vision_model_id = vision_model_id or settings.vision_model_name
        self._region_name = region_name or settings.aws_region
        self._bedrock_client = bedrock_client

    def _get_client(self) -> Any:
        if self._bedrock_client is None:
            session = (
                boto3.Session(profile_name=settings.aws_profile, region_name=self._region_name)
                if settings.aws_profile
                else boto3.Session(region_name=self._region_name)
            )
            self._bedrock_client = session.client("bedrock-runtime", region_name=self._region_name)
        return self._bedrock_client

    def load_published_catalog(self) -> list[dict[str, Any]]:
        """Build a unified catalog of all published DIGEMID medicine presentations (cards + PDFs)."""
        reviewed_cards = self._card_store._load_live_reviewed_cards()
        cards_by_doc_id = {int(c["document_id"]): c for c in reviewed_cards}

        with self._engine.connect() as conn:
            docs = conn.execute(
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

        catalog: list[dict[str, Any]] = []
        for doc in docs:
            fname = str(doc["filename"])
            if fname.lower().startswith(_LEGAL_PREFIXES):
                continue
            doc_id = int(doc["id"])
            if doc_id in cards_by_doc_id:
                c = cards_by_doc_id[doc_id]
                catalog.append(
                    {
                        "document_id": doc_id,
                        "doc_hash": str(c["doc_hash"]),
                        "filename": fname,
                        "display_name": str(c["display_name"]),
                        "active_ingredient": str(c["active_ingredient"]),
                        "secondary_ingredients": list(c.get("secondary_ingredients") or []),
                        "formulation": str(c.get("formulation") or ""),
                        "strength": str(c.get("strength") or ""),
                        "is_combination": bool(c.get("is_combination", False)),
                        "has_reviewed_card": True,
                    }
                )
            else:
                prof = _parse_filename_profile(fname)
                norm = prof["norm"]
                # Infer primary ingredient & combination status from filename tokens.
                sec_list: list[str] = []
                is_combo = False
                if "paracetamol" in norm and any(
                    k in norm for k in ("cafeina", "ibuprofeno", "fenilefrina", "butilbromuro", "aas")
                ):
                    is_combo = True
                    for k in ("cafeina", "ibuprofeno", "fenilefrina", "guaifenesina", "acido acetilsalicilico", "butilbromuro"):
                        if k in norm or (k == "acido acetilsalicilico" and "aas" in norm):
                            sec_list.append(k)
                    primary = "paracetamol"
                elif "dextrometorfano" in norm and "guaifenesina" in norm:
                    is_combo = True
                    primary = "dextrometorfano"
                    sec_list = ["guaifenesina"]
                elif "dobesilato" in norm and "lidocaina" in norm:
                    is_combo = True
                    primary = "dobesilato de calcio"
                    sec_list = ["lidocaina"]
                else:
                    # Take leading drug tokens before digits or form words.
                    first_part = re.split(
                        r"\d|tableta|capsula|solucion|suspension|jarabe|gel|crema|pomada|parche|polvo",
                        norm,
                        maxsplit=1,
                    )[0].strip()
                    primary = normalize_ingredient(first_part) or norm.split()[0]

                # Infer strength cleanly from filename digits + units (e.g. SIMETICONA80 -> 80 mg).
                strength_str = prof["strengths"][0] if prof["strengths"] else ""
                if not strength_str:
                    num_match = re.search(r"\b(\d+(?:\.\d+)?)\b", norm)
                    if num_match:
                        strength_str = f"{num_match.group(1)} mg"

                catalog.append(
                    {
                        "document_id": doc_id,
                        "doc_hash": str(doc["doc_hash"]),
                        "filename": fname,
                        "display_name": prof["display_name"],
                        "active_ingredient": primary,
                        "secondary_ingredients": sec_list,
                        "formulation": prof["formulation"],
                        "strength": strength_str,
                        "is_combination": is_combo,
                        "has_reviewed_card": False,
                    }
                )
        return catalog

    def _transcribe_image_with_bedrock(
        self,
        clean_jpeg_bytes: bytes,
    ) -> tuple[ExtractedMedicinePackage, list[ModelUsage]]:
        tool_schema = ExtractedMedicinePackage.model_json_schema()
        client = self._get_client()

        response = client.converse(
            modelId=self._vision_model_id,
            system=[{"text": _VISION_SYSTEM_PROMPT}],
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "image": {
                                "format": "jpeg",
                                "source": {"bytes": clean_jpeg_bytes},
                            }
                        },
                        {
                            "text": (
                                "Lee cuidadosamente el empaque de medicamento en esta foto y extrae "
                                "los campos visibles usando ExtractMedicinePackage. No adivines valores ilegibles."
                            )
                        },
                    ],
                }
            ],
            toolConfig={
                "tools": [
                    {
                        "toolSpec": {
                            "name": "ExtractMedicinePackage",
                            "description": "Extrae los campos visibles del empaque del medicamento.",
                            "inputSchema": {"json": tool_schema},
                        }
                    }
                ],
                "toolChoice": {"tool": {"name": "ExtractMedicinePackage"}},
            },
            inferenceConfig={"temperature": 0.0, "maxTokens": 600},
        )

        usage_raw = response.get("usage") or {}
        usages = [
            ModelUsage(
                stage="answer",
                provider="bedrock",
                model=self._vision_model_id,
                input_tokens=usage_raw.get("inputTokens"),
                output_tokens=usage_raw.get("outputTokens"),
            )
        ]

        content_blocks = response.get("output", {}).get("message", {}).get("content", [])
        for block in content_blocks:
            tool_use = block.get("toolUse")
            if tool_use and tool_use.get("input") is not None:
                return ExtractedMedicinePackage.model_validate(tool_use["input"]), usages

        # Fallback: parse JSON from text block if model emitted raw text.
        for block in content_blocks:
            txt = block.get("text")
            if txt:
                start, end = txt.find("{"), txt.rfind("}")
                if start != -1 and end > start:
                    return ExtractedMedicinePackage.model_validate_json(txt[start : end + 1]), usages

        return ExtractedMedicinePackage(
            quality_issues=["blur"],
            confidence="low",
            notes="No se pudo estructurar la lectura de la imagen.",
        ), usages

    def identify_photo(self, raw_bytes: bytes) -> PhotoIdentifyResponse:
        t0 = time.perf_counter()
        clean_jpeg, _, _ = sanitize_photo_bytes(raw_bytes)
        extracted, usages = self._transcribe_image_with_bedrock(clean_jpeg)

        catalog = self.load_published_catalog()
        reg_hashes = (
            _extract_registration_doc_hashes(
                self._engine,
                collection=self._collection,
                registration_number=extracted.registration_number,
            )
            if extracted.registration_number.strip()
            else set()
        )
        match_status, candidates, guidance = match_extracted_package(
            extracted,
            catalog=catalog,
            registration_doc_hashes=reg_hashes,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        cost_usd = estimate_cost_usd(usages)
        return PhotoIdentifyResponse(
            match_status=match_status,
            extracted=extracted,
            candidates=candidates,
            guidance=guidance,
            metadata_stripped=True,
            retained=False,
            elapsed_ms=elapsed_ms,
            estimated_cost_usd=cost_usd,
            vision_model=self._vision_model_id,
        )

    def rematch_fields(self, extracted: ExtractedMedicinePackage) -> PhotoIdentifyResponse:
        """Instant deterministic re-matching ($0.00) when the user corrects extracted box fields."""
        t0 = time.perf_counter()
        catalog = self.load_published_catalog()
        reg_hashes = (
            _extract_registration_doc_hashes(
                self._engine,
                collection=self._collection,
                registration_number=extracted.registration_number,
            )
            if extracted.registration_number.strip()
            else set()
        )
        match_status, candidates, guidance = match_extracted_package(
            extracted,
            catalog=catalog,
            registration_doc_hashes=reg_hashes,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return PhotoIdentifyResponse(
            match_status=match_status,
            extracted=extracted,
            candidates=candidates,
            guidance=guidance,
            metadata_stripped=True,
            retained=False,
            elapsed_ms=elapsed_ms,
            estimated_cost_usd=0.0,
            vision_model="deterministic-rematch",
        )
