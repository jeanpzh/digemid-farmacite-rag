"""Unit tests for EXIF-stripping photo sanitization and deterministic DIGEMID box matching (#7)."""

from __future__ import annotations

import io

from PIL import Image
import pytest

from app.services.medicine_photo import (
    MAX_IMAGE_EDGE,
    MAX_PHOTO_BYTES,
    ExtractedMedicinePackage,
    match_extracted_package,
    sanitize_photo_bytes,
)


def _sample_catalog() -> list[dict]:
    return [
        {
            "document_id": 19,
            "doc_hash": "h-para-500",
            "filename": "PARACETAMOL500_Tableta.pdf",
            "display_name": "Paracetamol 500 mg Tableta",
            "active_ingredient": "paracetamol",
            "secondary_ingredients": [],
            "formulation": "tableta",
            "strength": "500 mg",
            "is_combination": False,
            "has_reviewed_card": True,
        },
        {
            "document_id": 28,
            "doc_hash": "h-para-325",
            "filename": "PARACETAMOL325_TABLETA.pdf",
            "display_name": "Paracetamol 325 mg Tableta",
            "active_ingredient": "paracetamol",
            "secondary_ingredients": [],
            "formulation": "tableta",
            "strength": "325 mg",
            "is_combination": False,
            "has_reviewed_card": False,
        },
        {
            "document_id": 27,
            "doc_hash": "h-para-caf",
            "filename": "PARACETAMOL500_CAFEINA65_TABLETA.pdf",
            "display_name": "Paracetamol 500 mg + Cafeína 65 mg Tableta recubierta",
            "active_ingredient": "paracetamol",
            "secondary_ingredients": ["cafeina"],
            "formulation": "tableta recubierta",
            "strength": "500 mg + 65 mg",
            "is_combination": True,
            "has_reviewed_card": True,
        },
        {
            "document_id": 30,
            "doc_hash": "h-sim-40",
            "filename": "SIMETICONA40_TABLETA.pdf",
            "display_name": "Simeticona 40 mg Tableta",
            "active_ingredient": "simeticona",
            "secondary_ingredients": [],
            "formulation": "tableta",
            "strength": "40 mg",
            "is_combination": False,
            "has_reviewed_card": False,
        },
        {
            "document_id": 31,
            "doc_hash": "h-sim-80",
            "filename": "SIMETICONA80_TABLETA.pdf",
            "display_name": "Simeticona 80 mg Tableta",
            "active_ingredient": "simeticona",
            "secondary_ingredients": [],
            "formulation": "tableta",
            "strength": "80 mg",
            "is_combination": False,
            "has_reviewed_card": False,
        },
        {
            "document_id": 32,
            "doc_hash": "h-sim-240",
            "filename": "SIMETICONA240_CAPSULA.pdf",
            "display_name": "Simeticona 240 mg Cápsula",
            "active_ingredient": "simeticona",
            "secondary_ingredients": [],
            "formulation": "capsula",
            "strength": "240 mg",
            "is_combination": False,
            "has_reviewed_card": False,
        },
    ]


def test_sanitize_photo_bytes_strips_exif_and_resizes_large_images():
    img = Image.new("RGB", (2400, 1600), color=(240, 244, 248))
    exif = Image.Exif()
    exif[271] = "SecretPhoneBrand"  # Make
    exif[272] = "GPSCameraModel"  # Model
    raw_buf = io.BytesIO()
    img.save(raw_buf, format="JPEG", exif=exif.tobytes())
    raw_bytes = raw_buf.getvalue()
    assert b"SecretPhoneBrand" in raw_bytes

    clean_bytes, w, h = sanitize_photo_bytes(raw_bytes)
    assert max(w, h) <= MAX_IMAGE_EDGE
    assert b"SecretPhoneBrand" not in clean_bytes
    with Image.open(io.BytesIO(clean_bytes)) as clean_img:
        assert len(clean_img.getexif()) == 0


def test_sanitize_photo_bytes_rejects_invalid_and_oversized_inputs():
    with pytest.raises(ValueError, match="imagen válida"):
        sanitize_photo_bytes(b"not-a-real-image-payload")
    with pytest.raises(ValueError, match="6 MB"):
        sanitize_photo_bytes(b"\x00" * (MAX_PHOTO_BYTES + 1))


def test_match_extracted_package_distinguishes_strengths_combos_and_out_of_corpus():
    catalog = _sample_catalog()

    # 1. Exact single-ingredient presentation
    status, cands, _ = match_extracted_package(
        ExtractedMedicinePackage(
            active_ingredient="paracetamol",
            strength="500 mg",
            formulation="tableta",
            confidence="high",
        ),
        catalog=catalog,
    )
    assert status == "exact_candidate"
    assert cands[0].filename == "PARACETAMOL500_Tableta.pdf"

    # 2. Near-identical strength (80 mg vs 40 mg & 240 mg)
    status_sim, cands_sim, _ = match_extracted_package(
        ExtractedMedicinePackage(
            active_ingredient="simeticona",
            strength="80 mg",
            formulation="tableta",
            confidence="high",
        ),
        catalog=catalog,
    )
    assert status_sim == "exact_candidate"
    assert cands_sim[0].filename == "SIMETICONA80_TABLETA.pdf"

    # 3. Combination box picks combo #1
    status_combo, cands_combo, _ = match_extracted_package(
        ExtractedMedicinePackage(
            active_ingredient="paracetamol",
            secondary_ingredients=["cafeína"],
            strength="500 mg",
            formulation="tableta recubierta",
            confidence="high",
        ),
        catalog=catalog,
    )
    assert status_combo == "exact_candidate"
    assert cands_combo[0].filename == "PARACETAMOL500_CAFEINA65_TABLETA.pdf"

    # 4. Partial label missing strength forces needs_confirmation instead of guessing
    status_part, cands_part, _ = match_extracted_package(
        ExtractedMedicinePackage(
            active_ingredient="paracetamol",
            strength="",
            formulation="tableta",
            quality_issues=["partial_label", "missing_strength"],
            confidence="medium",
        ),
        catalog=catalog,
    )
    assert status_part == "needs_confirmation"
    assert len(cands_part) >= 2

    # 5. Out-of-corpus prescription antibiotic returns not_in_corpus with zero false acceptance
    status_ooc, cands_ooc, _ = match_extracted_package(
        ExtractedMedicinePackage(
            active_ingredient="amoxicilina",
            strength="500 mg",
            formulation="cápsula",
            confidence="high",
        ),
        catalog=catalog,
    )
    assert status_ooc == "not_in_corpus"
    assert cands_ooc == []

    # 6. Non-medicine photo abstains immediately
    status_non, cands_non, _ = match_extracted_package(
        ExtractedMedicinePackage(
            quality_issues=["non_medicine_image"],
            confidence="low",
        ),
        catalog=catalog,
    )
    assert status_non == "not_in_corpus"
    assert cands_non == []


def test_match_extracted_package_does_not_confuse_acids_or_strength_substrings():
    aspirin = {
        **_sample_catalog()[0],
        "filename": "ACIDO_ACETILSALICILICO500_Tableta.pdf",
        "display_name": "Ácido acetilsalicílico 500 mg Tableta",
        "active_ingredient": "ácido acetilsalicílico",
    }
    status, candidates, _ = match_extracted_package(
        ExtractedMedicinePackage(
            active_ingredient="ácido mefenámico", strength="500 mg", formulation="tableta", confidence="high"
        ),
        catalog=[aspirin],
    )
    assert status != "exact_candidate"
    assert candidates == []

    simeticona_240 = {
        **_sample_catalog()[0],
        "filename": "SIMETICONA240.pdf",
        "display_name": "Simeticona 240 mg Tableta",
        "active_ingredient": "simeticona",
        "strength": "",
    }
    status, _, _ = match_extracted_package(
        ExtractedMedicinePackage(
            active_ingredient="simeticona", strength="40 mg", formulation="tableta", confidence="high"
        ),
        catalog=[simeticona_240],
    )
    assert status != "exact_candidate"
