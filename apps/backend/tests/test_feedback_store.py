"""Unit tests for feedback intake, PII redaction, deduplication, and golden-case export (#3)."""

import pytest
from sqlalchemy import create_engine, text

from app.services.feedback_store import (
    FeedbackStore,
    build_promoted_case_id,
    compute_feedback_fingerprint,
    draft_to_golden_case,
    redact_clinical_pii,
)


def test_redact_clinical_pii_scrubs_dni_phone_email_and_name():
    raw = (
        "Hola, me llamo Juan Perez, mi DNI 45678912, cel 987654321 y correo juan@example.com. "
        "¿Puedo tomar diclofenaco sódico 10 mg/g?"
    )
    redacted, kinds = redact_clinical_pii(raw)

    assert "Juan Perez" not in redacted
    assert "45678912" not in redacted
    assert "987654321" not in redacted
    assert "juan@example.com" not in redacted
    assert "diclofenaco sódico 10 mg/g" in redacted
    assert set(kinds) == {"dni", "phone", "email", "name"}


def test_fingerprint_collapses_accents_and_punctuation():
    fp1 = compute_feedback_fingerprint("¿Cuál es la dosis máxima de diclofenaco sódico?", "wrong_source")
    fp2 = compute_feedback_fingerprint("Cual es la dosis maxima de diclofenaco sodico", "wrong_source")
    fp3 = compute_feedback_fingerprint("Cual es la dosis maxima de diclofenaco sodico", "wrong_dosage")

    assert fp1 == fp2
    assert fp1 != fp3


def test_draft_to_golden_case_matches_runner_contract():
    case = draft_to_golden_case(
        {
            "id": 7,
            "promoted_case_id": "fb-0007-dosis-maxima-diclofenaco",
            "case_category": "standalone",
            "redacted_question": "¿Cuál es la dosis máxima de diclofenaco sódico gel?",
            "reference_answer": "La dosis máxima diaria es de 16 g de gel (160 mg).",
            "expected_refusal": False,
            "expected_sources": [{"filename": "DICLOFENACO_SODICO_Gel.pdf", "page": 1}],
            "dataset_split": "regression_feedback",
        }
    )

    assert case["case_id"] == "fb-0007-dosis-maxima-diclofenaco"
    assert case["category"] == "standalone"
    assert case["dataset_split"] == "regression_feedback"
    assert case["history"] == []
    assert case["expected_refusal"] is False
    assert case["expected_sources"] == [{"filename": "DICLOFENACO_SODICO_Gel.pdf", "page": 1}]


def test_build_promoted_case_id_is_deterministic_and_clean():
    assert build_promoted_case_id(3, "¿Dosis máxima del diclofenaco sódico 10 mg/g?") == (
        "fb-0003-dosis-maxima-del-diclofenaco"
    )


def test_feedback_store_idempotency_deduplication_and_approval_lifecycle():
    # Use in-memory SQLite attached as schema 'rag' to exercise full SQLAlchemy queries cleanly.
    db_engine = create_engine("sqlite:///:memory:")
    with db_engine.begin() as conn:
        conn.execute(text("ATTACH DATABASE ':memory:' AS rag"))
        conn.execute(
            text(
                """
                CREATE TABLE rag.feedback_drafts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    turn_id TEXT NOT NULL UNIQUE,
                    fingerprint TEXT NOT NULL,
                    report_count INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'draft',
                    reason_category TEXT NOT NULL,
                    user_comment TEXT NOT NULL DEFAULT '',
                    question TEXT NOT NULL,
                    redacted_question TEXT NOT NULL,
                    pii_redactions JSON NOT NULL DEFAULT '[]',
                    observed_answer TEXT NOT NULL,
                    observed_citations JSON NOT NULL DEFAULT '[]',
                    case_category TEXT NOT NULL DEFAULT 'standalone',
                    expected_refusal BOOLEAN NOT NULL DEFAULT 0,
                    expected_sources JSON NOT NULL DEFAULT '[]',
                    reference_answer TEXT NOT NULL DEFAULT '',
                    rejection_reason TEXT,
                    dataset_split TEXT NOT NULL DEFAULT 'regression_feedback',
                    promoted_case_id TEXT UNIQUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    reviewed_at TIMESTAMP
                )
                """
            )
        )

    store = FeedbackStore(db_engine)

    # 1. First report creates draft #1 and redacts DNI.
    first = store.submit_feedback(
        turn_id="turn-1",
        reason_category="wrong_source",
        question="Mi DNI 12345678. ¿Dosis máxima de diclofenaco sódico?",
        observed_answer="Citó dietilamina [S1].",
        observed_citations=[{"label": "S1", "filename": "DICLOFENACO_DIETILAMINA11_Gel.pdf", "page": 1}],
        user_comment="Mostró dietilamina en vez de sódico.",
    )
    assert first["deduplicated"] is False
    assert first["merged_duplicate"] is False
    draft_id = first["draft"]["id"]
    assert "12345678" not in first["draft"]["redacted_question"]
    assert first["draft"]["report_count"] == 1

    # 2. Exact retry with same turn_id is idempotent.
    retry = store.submit_feedback(
        turn_id="turn-1",
        reason_category="wrong_source",
        question="Mi DNI 12345678. ¿Dosis máxima de diclofenaco sódico?",
        observed_answer="Citó dietilamina [S1].",
        observed_citations=[],
    )
    assert retry["deduplicated"] is True
    assert retry["draft"]["id"] == draft_id
    assert retry["draft"]["report_count"] == 1

    # 3. Different turn_id with same normalized question + reason merges into 1 draft.
    merged = store.submit_feedback(
        turn_id="turn-2",
        reason_category="wrong_source",
        question="Mi DNI 87654321. Dosis maxima de diclofenaco sodico",
        observed_answer="Citó dietilamina otra vez.",
        observed_citations=[],
        user_comment="Segundo reporte igual.",
    )
    assert merged["merged_duplicate"] is True
    assert merged["draft"]["id"] == draft_id
    assert merged["draft"]["report_count"] == 2

    # 4. Approving without reference_answer or expected_refusal raises ValueError.
    with pytest.raises(ValueError):
        store.adjudicate_draft(draft_id, action="approve")

    # 5. Approving with reference answer promotes it into golden regression format.
    approved = store.adjudicate_draft(
        draft_id,
        action="approve",
        redacted_question="¿Cuál es la dosis máxima de diclofenaco sódico gel?",
        reference_answer="La dosis máxima diaria es de 16 g de gel (160 mg).",
        expected_sources=[{"filename": "DICLOFENACO_SODICO_Gel.pdf", "page": 1}],
    )
    assert approved is not None
    assert approved["status"] == "approved"
    assert approved["promoted_case_id"].startswith("fb-0001-")

    exported = store.export_approved_cases()
    assert len(exported) == 1
    assert exported[0]["dataset_split"] == "regression_feedback"
    assert exported[0]["reference_answer"].startswith("La dosis máxima")

    metrics = store.get_metrics()
    assert metrics["total_drafts"] == 1
    assert metrics["approved_count"] == 1
    assert metrics["total_reports"] == 2
    assert metrics["duplicate_reports"] == 1
    assert metrics["duplicate_rate"] == pytest.approx(0.5)
    assert metrics["approval_rate"] == pytest.approx(1.0)
