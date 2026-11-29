"""Feedback intake, PII redaction, deduplication, and golden-case promotion (#3)."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import re
from statistics import median
from typing import Any, Literal
import unicodedata

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Engine,
    Integer,
    MetaData,
    Table,
    Text,
    desc,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB

FeedbackStatus = Literal["draft", "approved", "rejected"]
FeedbackReason = Literal[
    "wrong_source",
    "wrong_dosage",
    "missing_evidence",
    "unsafe_or_misleading",
    "other",
]
GoldenCategory = Literal["standalone", "followup", "multi_medicine", "out_of_domain"]

metadata = MetaData()

feedback_drafts_table = Table(
    "feedback_drafts",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("turn_id", Text, nullable=False, unique=True),
    Column("fingerprint", Text, nullable=False),
    Column("report_count", Integer, nullable=False, default=1),
    Column("status", Text, nullable=False, default="draft"),
    Column("reason_category", Text, nullable=False),
    Column("user_comment", Text, nullable=False, default=""),
    Column("question", Text, nullable=False),
    Column("redacted_question", Text, nullable=False),
    Column("pii_redactions", JSONB, nullable=False, default=list),
    Column("observed_answer", Text, nullable=False),
    Column("observed_citations", JSONB, nullable=False, default=list),
    Column("case_category", Text, nullable=False, default="standalone"),
    Column("expected_refusal", Boolean, nullable=False, default=False),
    Column("expected_sources", JSONB, nullable=False, default=list),
    Column("reference_answer", Text, nullable=False, default=""),
    Column("rejection_reason", Text),
    Column("dataset_split", Text, nullable=False, default="regression_feedback"),
    Column("promoted_case_id", Text, unique=True),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), server_default=func.now()),
    Column("reviewed_at", DateTime(timezone=True)),
    schema="rag",
)

_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
_PERU_PHONE_RE = re.compile(r"(?:\+?51[\s-]?)?\b9\d{2}[\s-]?\d{3}[\s-]?\d{3}\b")
_PERU_DNI_RE = re.compile(r"\b(?:dni[\s:.-]*)?\d{8}\b", re.IGNORECASE)
_SELF_NAME_RE = re.compile(
    r"\b(me llamo|mi nombre es|soy)\s+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+)?)",
    re.IGNORECASE,
)


def redact_clinical_pii(text: str) -> tuple[str, list[str]]:
    """Redact common personal identifiers (DNI, phone, email, self-reported name)."""
    redacted = text or ""
    found: list[str] = []

    if _EMAIL_RE.search(redacted):
        redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", redacted)
        found.append("email")
    if _PERU_PHONE_RE.search(redacted):
        redacted = _PERU_PHONE_RE.sub("[REDACTED_PHONE]", redacted)
        found.append("phone")
    if _PERU_DNI_RE.search(redacted):
        redacted = _PERU_DNI_RE.sub("[REDACTED_DNI]", redacted)
        found.append("dni")
    if _SELF_NAME_RE.search(redacted):
        redacted = _SELF_NAME_RE.sub(r"\1 [REDACTED_NAME]", redacted)
        found.append("name")

    return redacted.strip(), found


def compute_feedback_fingerprint(question: str, reason_category: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (question or "").lower())
    ascii_q = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    normalized = re.sub(r"[^a-z0-9]+", " ", ascii_q).strip()
    return sha256(f"{reason_category}:{normalized}".encode("utf-8")).hexdigest()


def build_promoted_case_id(draft_id: int, question: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (question or "").lower())
    ascii_q = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    tokens = [tok for tok in re.findall(r"[a-z0-9]+", ascii_q) if len(tok) >= 3][:4]
    slug = "-".join(tokens) or "caso"
    return f"fb-{draft_id:04d}-{slug}"


def draft_to_golden_case(draft: dict[str, Any]) -> dict[str, Any]:
    """Convert a reviewed draft into the exact schema consumed by golden_evaluation.py."""
    return {
        "case_id": draft.get("promoted_case_id") or build_promoted_case_id(int(draft["id"]), str(draft["redacted_question"])),
        "category": str(draft.get("case_category") or "standalone"),
        "question": str(draft["redacted_question"]),
        "history": [],
        "reference_answer": str(draft.get("reference_answer") or ""),
        "expected_refusal": bool(draft.get("expected_refusal", False)),
        "expected_sources": list(draft.get("expected_sources") or []),
        "dataset_split": str(draft.get("dataset_split") or "regression_feedback"),
        "source_draft_id": int(draft["id"]),
    }


def _serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    serialized = dict(row)
    for field in ("created_at", "updated_at", "reviewed_at"):
        value = serialized.get(field)
        if isinstance(value, datetime):
            serialized[field] = value.isoformat()
    return serialized


class FeedbackStore:
    def __init__(self, db_engine: Engine):
        self._engine = db_engine

    def submit_feedback(
        self,
        *,
        turn_id: str,
        reason_category: FeedbackReason,
        question: str,
        observed_answer: str,
        observed_citations: list[dict[str, Any]],
        user_comment: str = "",
    ) -> dict[str, Any]:
        redacted_q, redactions = redact_clinical_pii(question)
        redacted_comment, comment_redactions = redact_clinical_pii(user_comment)
        all_redactions = sorted(set([*redactions, *comment_redactions]))
        fingerprint = compute_feedback_fingerprint(redacted_q, reason_category)

        with self._engine.begin() as connection:
            # 1. Exact turn_id retry -> idempotent no-op.
            existing_turn = connection.execute(
                select(feedback_drafts_table).where(
                    feedback_drafts_table.c.turn_id == turn_id
                )
            ).mappings().one_or_none()
            if existing_turn is not None:
                return {
                    "draft": _serialize_row(dict(existing_turn)),
                    "deduplicated": True,
                    "merged_duplicate": False,
                }

            # 2. Same normalized question + reason already open as draft -> merge & increment count.
            existing_fp = connection.execute(
                select(feedback_drafts_table)
                .where(
                    feedback_drafts_table.c.fingerprint == fingerprint,
                    feedback_drafts_table.c.status == "draft",
                )
                .order_by(feedback_drafts_table.c.created_at.asc())
                .limit(1)
            ).mappings().one_or_none()
            if existing_fp is not None:
                merged_comment = str(existing_fp["user_comment"] or "").strip()
                if redacted_comment and redacted_comment not in merged_comment:
                    merged_comment = (
                        f"{merged_comment}\n---\n{redacted_comment}".strip()
                        if merged_comment
                        else redacted_comment
                    )
                updated_row = connection.execute(
                    update(feedback_drafts_table)
                    .where(feedback_drafts_table.c.id == existing_fp["id"])
                    .values(
                        report_count=int(existing_fp["report_count"]) + 1,
                        user_comment=merged_comment,
                        updated_at=datetime.now(timezone.utc),
                    )
                    .returning(feedback_drafts_table)
                ).mappings().one()
                return {
                    "draft": _serialize_row(dict(updated_row)),
                    "deduplicated": False,
                    "merged_duplicate": True,
                }

            # 3. Fresh draft row.
            inserted = connection.execute(
                insert(feedback_drafts_table)
                .values(
                    turn_id=turn_id,
                    fingerprint=fingerprint,
                    report_count=1,
                    status="draft",
                    reason_category=reason_category,
                    user_comment=redacted_comment,
                    question=redacted_q,
                    redacted_question=redacted_q,
                    pii_redactions=all_redactions,
                    observed_answer=observed_answer,
                    observed_citations=observed_citations,
                )
                .returning(feedback_drafts_table)
            ).mappings().one()
            return {
                "draft": _serialize_row(dict(inserted)),
                "deduplicated": False,
                "merged_duplicate": False,
            }

    def list_drafts(
        self,
        *,
        status: Literal["all", "draft", "approved", "rejected"] = "all",
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        stmt = select(feedback_drafts_table)
        if status != "all":
            stmt = stmt.where(feedback_drafts_table.c.status == status)
        stmt = stmt.order_by(
            desc(feedback_drafts_table.c.created_at),
            desc(feedback_drafts_table.c.id),
        ).limit(limit)
        with self._engine.connect() as connection:
            rows = connection.execute(stmt).mappings().all()
            return [_serialize_row(dict(row)) for row in rows]

    def get_draft(self, draft_id: int) -> dict[str, Any] | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(feedback_drafts_table).where(feedback_drafts_table.c.id == draft_id)
            ).mappings().one_or_none()
            return _serialize_row(dict(row)) if row is not None else None

    def adjudicate_draft(
        self,
        draft_id: int,
        *,
        action: Literal["save", "approve", "reject"],
        redacted_question: str | None = None,
        case_category: GoldenCategory | None = None,
        expected_refusal: bool | None = None,
        expected_sources: list[dict[str, Any]] | None = None,
        reference_answer: str | None = None,
        rejection_reason: str | None = None,
    ) -> dict[str, Any] | None:
        with self._engine.begin() as connection:
            existing = connection.execute(
                select(feedback_drafts_table).where(feedback_drafts_table.c.id == draft_id)
            ).mappings().one_or_none()
            if existing is None:
                return None

            now = datetime.now(timezone.utc)
            next_question = (
                redacted_question.strip()
                if redacted_question is not None and redacted_question.strip()
                else str(existing["redacted_question"])
            )
            next_category = case_category or str(existing["case_category"])
            next_refusal = (
                expected_refusal
                if expected_refusal is not None
                else bool(existing["expected_refusal"])
            )
            next_sources = (
                expected_sources
                if expected_sources is not None
                else list(existing["expected_sources"] or [])
            )
            next_reference = (
                reference_answer.strip()
                if reference_answer is not None
                else str(existing["reference_answer"] or "")
            )

            updates: dict[str, Any] = {
                "redacted_question": next_question,
                "case_category": next_category,
                "expected_refusal": next_refusal,
                "expected_sources": next_sources,
                "reference_answer": next_reference,
                "updated_at": now,
            }

            if action == "approve":
                if not next_refusal and not next_reference:
                    raise ValueError(
                        "Debes ingresar una respuesta de referencia o marcar rechazo esperado antes de aprobar."
                    )
                updates["status"] = "approved"
                updates["rejection_reason"] = None
                updates["reviewed_at"] = now
                updates["promoted_case_id"] = (
                    existing["promoted_case_id"]
                    or build_promoted_case_id(draft_id, next_question)
                )
            elif action == "reject":
                reason = (rejection_reason or "").strip()
                if not reason:
                    raise ValueError("Debes indicar un motivo de rechazo.")
                updates["status"] = "rejected"
                updates["rejection_reason"] = reason
                updates["reviewed_at"] = now

            updated = connection.execute(
                update(feedback_drafts_table)
                .where(feedback_drafts_table.c.id == draft_id)
                .values(**updates)
                .returning(feedback_drafts_table)
            ).mappings().one()
            return _serialize_row(dict(updated))

    def export_approved_cases(self) -> list[dict[str, Any]]:
        approved = self.list_drafts(status="approved", limit=500)
        return [draft_to_golden_case(item) for item in approved]

    def get_metrics(self) -> dict[str, Any]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(
                    feedback_drafts_table.c.status,
                    feedback_drafts_table.c.report_count,
                    feedback_drafts_table.c.created_at,
                    feedback_drafts_table.c.reviewed_at,
                )
            ).mappings().all()

        total_drafts = len(rows)
        pending_count = sum(1 for r in rows if r["status"] == "draft")
        approved_count = sum(1 for r in rows if r["status"] == "approved")
        rejected_count = sum(1 for r in rows if r["status"] == "rejected")
        total_reports = sum(int(r["report_count"]) for r in rows)
        duplicate_reports = max(0, total_reports - total_drafts)
        duplicate_rate = (
            round(duplicate_reports / total_reports, 4) if total_reports > 0 else 0.0
        )
        reviewed_total = approved_count + rejected_count
        approval_rate = (
            round(approved_count / reviewed_total, 4) if reviewed_total > 0 else None
        )

        review_durations: list[float] = []
        for r in rows:
            if r["created_at"] is not None and r["reviewed_at"] is not None:
                delta = (r["reviewed_at"] - r["created_at"]).total_seconds()
                if delta >= 0:
                    review_durations.append(delta)

        return {
            "total_drafts": total_drafts,
            "pending_count": pending_count,
            "approved_count": approved_count,
            "rejected_count": rejected_count,
            "total_reports": total_reports,
            "duplicate_reports": duplicate_reports,
            "duplicate_rate": duplicate_rate,
            "approval_rate": approval_rate,
            "median_review_seconds": round(float(median(review_durations)), 1)
            if review_durations
            else None,
        }
