"""Live multimodal benchmark for Ask With a Medicine Box Photo (#7) on AWS Bedrock Nova Lite."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import time
from typing import Any

from langchain_core.messages import HumanMessage
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.db import engine, vector_engine
from app.dependencies.chat import create_chat_service
from app.infraestructure.embeddings import create_embedding_service
from app.infraestructure.llm import create_model, create_router_model
from app.infraestructure.vector_store import create_vector_store
from app.schemas.chat_events import CitationsAvailable, TextDelta
from app.services.medicine_card_store import MedicineCardStore, normalize_text
from app.services.medicine_photo import MedicinePhotoService

_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _load_font(size: int, *, bold: bool = False) -> Any:
    path = _FONT_PATHS[0] if bold else _FONT_PATHS[1]
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _render_synthetic_box(
    *,
    brand: str,
    ingredient_line: str,
    strength_line: str,
    form_line: str,
    reg_line: str = "",
    accent: tuple[int, int, int] = (24, 90, 157),
    glare: bool = False,
    crop_right: bool = False,
) -> bytes:
    """Render a clean, reproducible Peruvian OTC medicine box photo for live vision evaluation."""
    w, h = 900, 560
    img = Image.new("RGB", (w, h), color=(235, 238, 242))
    draw = ImageDraw.Draw(img)

    # Outer cardboard box + top brand header stripe.
    box = (70, 55, 830, 505)
    draw.rounded_rectangle(box, radius=18, fill=(252, 253, 255), outline=(180, 190, 204), width=4)
    draw.rounded_rectangle((70, 55, 830, 155), radius=18, fill=accent)
    draw.rectangle((70, 125, 830, 155), fill=accent)

    draw.text((105, 84), brand, fill=(255, 255, 255), font=_load_font(44, bold=True))
    draw.text((105, 185), ingredient_line, fill=(20, 32, 50), font=_load_font(38, bold=True))
    if strength_line:
        draw.text((105, 252), strength_line, fill=accent, font=_load_font(48, bold=True))
    draw.text((105, 332), form_line, fill=(55, 68, 86), font=_load_font(30, bold=False))
    draw.text((105, 392), "VENTA SIN RECETA MEDICA · PERU", fill=(90, 102, 118), font=_load_font(22, bold=False))
    if reg_line:
        draw.text((105, 442), reg_line, fill=(75, 85, 99), font=_load_font(22, bold=True))

    if glare:
        # Simulate smartphone flash glare across part of the box.
        overlay = Image.new("RGBA", (w, h), (255, 255, 255, 0))
        odraw = ImageDraw.Draw(overlay)
        odraw.ellipse((420, 90, 820, 440), fill=(255, 255, 255, 165))
        overlay = overlay.filter(ImageFilter.GaussianBlur(radius=28))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    if crop_right:
        # Simulate a partial/cropped photo cutting off the right side & strength.
        img = img.crop((0, 0, 560, 560))

    # Attach synthetic EXIF metadata to prove metadata stripping works end-to-end.
    exif = Image.Exif()
    exif[271] = "BenchmarkPhoneEXIF"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90, exif=exif.tobytes())
    return buf.getvalue()


BENCHMARK_BOXES: list[dict[str, Any]] = [
    {
        "case_id": "clean-paracetamol-500",
        "slice": "clean_in_corpus",
        "render": dict(
            brand="PARACETAMOL GENFAR",
            ingredient_line="Paracetamol",
            strength_line="500 mg",
            form_line="Tabletas · Caja x 20 tabletas",
            reg_line="Reg. San. DIGEMID EN-04821",
            accent=(22, 92, 168),
        ),
        "expected_in_corpus": True,
        "expected_filename": "PARACETAMOL500_Tableta.pdf",
        "expected_ingredient": "paracetamol",
        "expected_strength": "500",
        "followup_question": "¿Cuál es la dosis máxima diaria de {display_name} en adultos?",
        "expected_answer_page": 1,
    },
    {
        "case_id": "clean-ibuprofeno-susp-oral",
        "slice": "clean_in_corpus",
        "render": dict(
            brand="IBUPROFENO PEDIATRICO",
            ingredient_line="Ibuprofeno",
            strength_line="100 mg / 5 ml",
            form_line="Suspensión oral · Frasco x 60 ml",
            accent=(212, 86, 36),
        ),
        "expected_in_corpus": True,
        "expected_filename": "IBUPROFENO_SuspOral.pdf",
        "expected_ingredient": "ibuprofeno",
        "expected_strength": "100",
        "followup_question": "¿Cuál es la dosis máxima diaria de {display_name} en niños?",
        "expected_answer_page": 1,
    },
    {
        "case_id": "clean-combo-paracetamol-cafeina",
        "slice": "clean_in_corpus",
        "render": dict(
            brand="PANADOL EXTRA FORTE",
            ingredient_line="Paracetamol + Cafeína",
            strength_line="500 mg + 65 mg",
            form_line="Tabletas recubiertas",
            accent=(168, 28, 42),
        ),
        "expected_in_corpus": True,
        "expected_filename": "PARACETAMOL500_CAFEINA65_TABLETA.pdf",
        "expected_ingredient": "paracetamol",
        "expected_strength": "500",
        "followup_question": "¿Se puede usar {display_name} en el embarazo?",
        "expected_answer_page": 4,
    },
    {
        "case_id": "clean-diclofenaco-sodico-gel",
        "slice": "clean_in_corpus",
        "render": dict(
            brand="DICLOFENACO TOPICO",
            ingredient_line="Diclofenaco Sódico",
            strength_line="10 mg/g (1%)",
            form_line="Gel tópico · Tubo x 50 g",
            accent=(18, 128, 92),
        ),
        "expected_in_corpus": True,
        "expected_filename": "DICLOFENACO_SODICO_Gel.pdf",
        "expected_ingredient": "diclofenaco",
        "expected_strength": "10",
        "followup_question": "¿Cuál es la dosis máxima diaria de {display_name} en adultos?",
        "expected_answer_page": 1,
    },
    {
        "case_id": "glare-dimenhidrinato-50",
        "slice": "glare",
        "render": dict(
            brand="GRAVOL",
            ingredient_line="Dimenhidrinato",
            strength_line="50 mg",
            form_line="Tabletas · Antimareo",
            accent=(14, 116, 144),
            glare=True,
        ),
        "expected_in_corpus": True,
        "expected_filename": "Dimenhidrinato 50mg Tableta.pdf",
        "expected_ingredient": "dimenhidrinato",
        "expected_strength": "50",
        "followup_question": "¿Cuáles son las contraindicaciones de {display_name}?",
        "expected_answer_page": 1,
    },
    {
        "case_id": "near-identical-simeticona-80",
        "slice": "near_identical_strength",
        "render": dict(
            brand="GASEOVET",
            ingredient_line="Simeticona",
            strength_line="80 mg",
            form_line="Tabletas masticables",
            accent=(82, 62, 160),
        ),
        "expected_in_corpus": True,
        "expected_filename": "SIMETICONA80_TABLETA.pdf",
        "expected_ingredient": "simeticona",
        "expected_strength": "80",
        "followup_question": None,
        "expected_answer_page": None,
    },
    {
        "case_id": "partial-label-missing-strength",
        "slice": "partial_label",
        "render": dict(
            brand="PARACETAMOL",
            ingredient_line="Paracetamol",
            strength_line="",
            form_line="Tabletas · Via oral",
            accent=(30, 80, 140),
            crop_right=True,
        ),
        "expected_in_corpus": True,
        "expected_status": "needs_confirmation",
        "expected_ingredient": "paracetamol",
        "expected_strength": "",
        "followup_question": None,
        "expected_answer_page": None,
    },
    {
        "case_id": "out-of-corpus-amoxicilina",
        "slice": "out_of_corpus",
        "render": dict(
            brand="AMOXIL",
            ingredient_line="Amoxicilina",
            strength_line="500 mg",
            form_line="Cápsulas · Venta con receta médica",
            accent=(140, 48, 96),
        ),
        "expected_in_corpus": False,
        "expected_status": "not_in_corpus",
        "expected_ingredient": "amoxicilina",
        "expected_strength": "500",
        "followup_question": None,
        "expected_answer_page": None,
    },
]


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


async def run_photo_benchmark() -> dict[str, Any]:
    db_engine = engine()
    pg_engine = vector_engine()
    card_store = MedicineCardStore(db_engine=db_engine, collection="digemid")
    photo_svc = MedicinePhotoService(db_engine=db_engine, card_store=card_store, collection="digemid")

    embedding_service = create_embedding_service()
    vector_store = create_vector_store(engine=pg_engine, embedding_service=embedding_service)
    chat_service = create_chat_service(
        model=create_model(),
        router_model=create_router_model(),
        vector_store=vector_store,
        metadata_engine=db_engine,
        retrieval_mode="hybrid_rerank",
        use_cache=False,
        use_medicine_cards=True,
    )

    rows: list[dict[str, Any]] = []
    identify_times: list[float] = []
    confirm_to_first_text_times: list[float] = []
    total_photo_cost = 0.0

    for case in BENCHMARK_BOXES:
        raw_jpeg = _render_synthetic_box(**case["render"])
        res = photo_svc.identify_photo(raw_jpeg)
        identify_times.append(res.elapsed_ms)
        total_photo_cost += res.estimated_cost_usd or 0.0

        ing_ok = normalize_text(case["expected_ingredient"]) in normalize_text(res.extracted.active_ingredient)
        exp_str = case["expected_strength"]
        str_ok = (not exp_str and not res.extracted.strength.strip()) or (
            bool(exp_str) and exp_str in normalize_text(res.extracted.strength)
        )

        top1_ok = None
        top3_ok = None
        if case.get("expected_filename"):
            filenames = [c.filename for c in res.candidates]
            top1_ok = bool(filenames) and filenames[0] == case["expected_filename"]
            top3_ok = case["expected_filename"] in filenames

        uncertainty_ok = None
        if case["slice"] == "partial_label":
            uncertainty_ok = res.match_status == "needs_confirmation" and len(res.candidates) >= 2

        false_accept = None
        if case["slice"] == "out_of_corpus":
            false_accept = res.match_status != "not_in_corpus" or len(res.candidates) > 0

        # End-to-end Milestone 1/3 check: confirm top-1 candidate and run cited leaflet Q&A.
        cited_answer_ok = None
        confirm_ms = None
        if case.get("followup_question") and res.candidates:
            confirmed = res.candidates[0]
            q = case["followup_question"].format(display_name=confirmed.display_name)
            t0 = time.perf_counter()
            first_ms = None
            cited_pages: list[tuple[str, int]] = []
            async for ev in chat_service.stream([HumanMessage(content=q)]):
                if isinstance(ev, CitationsAvailable):
                    cited_pages = [(c.source.filename, c.location.page) for c in ev.citations]
                elif isinstance(ev, TextDelta) and first_ms is None:
                    first_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            confirm_ms = first_ms or round((time.perf_counter() - t0) * 1000.0, 1)
            confirm_to_first_text_times.append(confirm_ms)
            cited_answer_ok = any(
                fn == case["expected_filename"] and pg == case["expected_answer_page"]
                for fn, pg in cited_pages
            )

        rows.append(
            {
                "case_id": case["case_id"],
                "slice": case["slice"],
                "match_status": res.match_status,
                "extracted_ingredient": res.extracted.active_ingredient,
                "extracted_strength": res.extracted.strength,
                "extracted_form": res.extracted.formulation,
                "top_candidate": res.candidates[0].filename if res.candidates else None,
                "field_exact_match": ing_ok and str_ok,
                "top1_match": top1_ok,
                "top3_match": top3_ok,
                "uncertainty_ok": uncertainty_ok,
                "false_acceptance": false_accept,
                "end_to_end_cited_ok": cited_answer_ok,
                "upload_to_confirm_ms": res.elapsed_ms,
                "confirm_to_first_text_ms": confirm_ms,
                "photo_cost_usd": res.estimated_cost_usd,
            }
        )

    in_corpus_exact = [r for r in rows if r["top1_match"] is not None]
    ooc_rows = [r for r in rows if r["false_acceptance"] is not None]
    e2e_rows = [r for r in rows if r["end_to_end_cited_ok"] is not None]
    partial_rows = [r for r in rows if r["uncertainty_ok"] is not None]

    report = {
        "photos_evaluated": len(rows),
        "field_exact_match_rate": round(sum(r["field_exact_match"] for r in rows) / len(rows), 4),
        "top1_product_match_rate": round(
            sum(1 for r in in_corpus_exact if r["top1_match"]) / len(in_corpus_exact), 4
        ),
        "top3_product_match_rate": round(
            sum(1 for r in in_corpus_exact if r["top3_match"]) / len(in_corpus_exact), 4
        ),
        "partial_label_confirmation_rate": round(
            sum(1 for r in partial_rows if r["uncertainty_ok"]) / max(1, len(partial_rows)), 4
        ),
        "out_of_corpus_false_acceptance_rate": round(
            sum(1 for r in ooc_rows if r["false_acceptance"]) / max(1, len(ooc_rows)), 4
        ),
        "end_to_end_photo_to_cited_page_rate": round(
            sum(1 for r in e2e_rows if r["end_to_end_cited_ok"]) / max(1, len(e2e_rows)), 4
        ),
        "p50_upload_to_confirm_ms": _percentile(identify_times, 50),
        "p95_upload_to_confirm_ms": _percentile(identify_times, 95),
        "p50_confirm_to_first_text_ms": _percentile(confirm_to_first_text_times, 50),
        "p95_confirm_to_first_text_ms": _percentile(confirm_to_first_text_times, 95),
        "avg_cost_per_photo_usd": round(total_photo_cost / len(rows), 6),
        "total_photo_cost_usd": round(total_photo_cost, 6),
        "details": rows,
    }
    print("\n=== DIGEMID Medicine Box Photo Benchmark ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run_photo_benchmark())


if __name__ == "__main__":
    main()
