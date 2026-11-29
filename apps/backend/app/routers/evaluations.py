from __future__ import annotations

import asyncio

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app.dependencies.providers import (
    get_chat_service,
    get_citation_verifier,
    get_eval_store,
    get_feedback_store,
    get_ragas_evaluator,
)
from app.routers.chat import limiter
from app.services.chat import ChatService
from app.services.citation_verifier import (
    CitationPassage,
    CitationVerificationReport,
    CitationVerifier,
)
from app.services.eval_store import EvalStore
from app.services.feedback_store import (
    FeedbackReason,
    FeedbackStore,
    GoldenCategory,
    draft_to_golden_case,
)
from app.services.golden_evaluation import evaluate_case
from app.services.ragas_evaluator import RagasEvaluator, TurnEvaluation

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


class TurnEvaluationRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    answer: str = Field(min_length=1, max_length=12000)
    contexts: list[str] = Field(default_factory=list, max_length=20)


class CitationVerificationRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    answer: str = Field(min_length=1, max_length=12000)
    citations: list[CitationPassage] = Field(default_factory=list, max_length=20)
    deterministic_only: bool = False


class FeedbackCitationRef(BaseModel):
    label: str = Field(max_length=20)
    chunk_id: str = Field(default="", max_length=200)
    document_id: str = Field(default="", max_length=200)
    document_version: str = Field(default="", max_length=200)
    filename: str = Field(default="", max_length=500)
    page: int | None = None


class FeedbackSubmissionRequest(BaseModel):
    turn_id: str = Field(min_length=1, max_length=200)
    reason_category: FeedbackReason
    question: str = Field(min_length=1, max_length=4000)
    observed_answer: str = Field(min_length=1, max_length=12000)
    observed_citations: list[FeedbackCitationRef] = Field(default_factory=list, max_length=20)
    user_comment: str = Field(default="", max_length=2000)


class ExpectedSourceRef(BaseModel):
    filename: str = Field(min_length=1, max_length=500)
    page: int | None = Field(default=None, ge=1)


class FeedbackAdjudicationRequest(BaseModel):
    action: Literal["save", "approve", "reject"]
    redacted_question: str | None = Field(default=None, max_length=4000)
    case_category: GoldenCategory | None = None
    expected_refusal: bool | None = None
    expected_sources: list[ExpectedSourceRef] | None = None
    reference_answer: str | None = Field(default=None, max_length=6000)
    rejection_reason: str | None = Field(default=None, max_length=1000)


@router.get("/runs", summary="List RAGAS evaluation runs")
async def list_evaluation_runs(
    limit: int = Query(default=20, ge=1, le=100),
    store: EvalStore = Depends(get_eval_store),
) -> dict[str, object]:
    runs = await asyncio.to_thread(store.list_runs, limit=limit)
    return {"runs": runs}


@router.get("/runs/{run_id}", summary="Get one RAGAS evaluation run with per-case results")
async def get_evaluation_run(
    run_id: int,
    store: EvalStore = Depends(get_eval_store),
) -> dict[str, object]:
    detail = await asyncio.to_thread(store.get_run_detail, run_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Evaluation run not found")
    return detail


@router.post("/turn", summary="Evaluate a single chat turn with reference-free RAGAS")
@limiter.limit("10/minute")
async def evaluate_chat_turn(
    request: Request,
    response: Response,
    payload: TurnEvaluationRequest,
    evaluator: RagasEvaluator = Depends(get_ragas_evaluator),
) -> TurnEvaluation:
    return await evaluator.evaluate_turn(
        question=payload.question,
        answer=payload.answer,
        contexts=payload.contexts,
    )


@router.post(
    "/verify-citations",
    summary="Verify each factual claim against the exact PDF passage(s) it cites",
)
@limiter.limit("20/minute")
async def verify_turn_citations(
    request: Request,
    response: Response,
    payload: CitationVerificationRequest,
    verifier: CitationVerifier = Depends(get_citation_verifier),
) -> CitationVerificationReport:
    report = await verifier.verify(
        question=payload.question,
        answer=payload.answer,
        citations=payload.citations,
        deterministic_only=payload.deterministic_only,
    )
    if report.flagged_count > 0:
        chat_service = getattr(request.app.state, "chat_service", None)
        answer_cache = getattr(chat_service, "_answer_cache", None)
        if answer_cache is not None:
            await asyncio.to_thread(answer_cache.evict_by_question, payload.question)
    return report


@router.post("/feedback", summary="Submit a user problem flag for an assistant turn")
@limiter.limit("30/minute")
async def submit_turn_feedback(
    request: Request,
    response: Response,
    payload: FeedbackSubmissionRequest,
    store: FeedbackStore = Depends(get_feedback_store),
) -> dict[str, object]:
    return await asyncio.to_thread(
        store.submit_feedback,
        turn_id=payload.turn_id,
        reason_category=payload.reason_category,
        question=payload.question,
        observed_answer=payload.observed_answer,
        observed_citations=[c.model_dump() for c in payload.observed_citations],
        user_comment=payload.user_comment,
    )


@router.get("/feedback", summary="List feedback drafts and queue adjudication metrics")
async def list_feedback_drafts(
    status: Literal["all", "draft", "approved", "rejected"] = Query(default="all"),
    limit: int = Query(default=50, ge=1, le=200),
    store: FeedbackStore = Depends(get_feedback_store),
) -> dict[str, object]:
    drafts, metrics = await asyncio.gather(
        asyncio.to_thread(store.list_drafts, status=status, limit=limit),
        asyncio.to_thread(store.get_metrics),
    )
    return {"drafts": drafts, "metrics": metrics}


@router.get("/feedback/export", summary="Export approved feedback drafts as golden runner JSON")
async def export_approved_feedback(
    store: FeedbackStore = Depends(get_feedback_store),
) -> dict[str, object]:
    cases = await asyncio.to_thread(store.export_approved_cases)
    return {"dataset_split": "regression_feedback", "count": len(cases), "cases": cases}


@router.patch("/feedback/{draft_id}", summary="Edit, approve, or reject a feedback draft")
async def adjudicate_feedback_draft(
    draft_id: int,
    payload: FeedbackAdjudicationRequest,
    store: FeedbackStore = Depends(get_feedback_store),
) -> dict[str, object]:
    try:
        updated = await asyncio.to_thread(
            store.adjudicate_draft,
            draft_id,
            action=payload.action,
            redacted_question=payload.redacted_question,
            case_category=payload.case_category,
            expected_refusal=payload.expected_refusal,
            expected_sources=(
                [s.model_dump() for s in payload.expected_sources]
                if payload.expected_sources is not None
                else None
            ),
            reference_answer=payload.reference_answer,
            rejection_reason=payload.rejection_reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Feedback draft not found")
    return {
        "draft": updated,
        "golden_case": draft_to_golden_case(updated)
        if updated["status"] == "approved"
        else None,
    }


@router.post(
    "/feedback/{draft_id}/replay",
    summary="Replay a feedback draft against the active pipeline and score with RAGAS",
)
@limiter.limit("6/minute")
async def replay_feedback_draft(
    request: Request,
    response: Response,
    draft_id: int,
    store: FeedbackStore = Depends(get_feedback_store),
    chat_service: ChatService = Depends(get_chat_service),
    evaluator: RagasEvaluator = Depends(get_ragas_evaluator),
) -> dict[str, object]:
    draft = await asyncio.to_thread(store.get_draft, draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="Feedback draft not found")
    golden_case = draft_to_golden_case(draft)
    result = await evaluate_case(chat_service, evaluator, golden_case)
    return {"golden_case": golden_case, "evaluation": result}
