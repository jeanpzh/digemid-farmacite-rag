"""Benchmark structured per-medicine cards vs. ordinary hybrid+rerank RAG (#5)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path
import re
import time
from typing import Any

from langchain_core.messages import HumanMessage
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import engine, vector_engine
from app.dependencies.chat import create_chat_service
from app.infraestructure.embeddings import create_embedding_service
from app.infraestructure.llm import create_model, create_router_model
from app.infraestructure.vector_store import create_vector_store
from app.schemas.chat_events import (
    CitationsAvailable,
    TextDelta,
    TurnMetricsReported,
)
from app.services.medicine_card_store import (
    invalidate_medicine_cards_for_document,
    normalize_text,
)
from app.settings import settings

DEFAULT_CARDS_BENCHMARK_PATH = (
    Path(__file__).resolve().parents[2]
    / "evals"
    / "digemid_medicine_cards_benchmark.json"
)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


def _matches_requirement_groups(answer_text: str, groups: list[list[str]]) -> bool:
    norm = normalize_text(answer_text)
    for alternatives in groups:
        if not any(normalize_text(opt) in norm for opt in alternatives):
            return False
    return True


async def _run_turn(chat_service: Any, question: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    parts: list[str] = []
    citations: list[dict[str, Any]] = []
    answer_source: str | None = None
    cost_usd: float | None = None

    async for event in chat_service.stream([HumanMessage(content=question)]):
        if isinstance(event, TextDelta):
            parts.append(event.text)
        elif isinstance(event, CitationsAvailable):
            citations = [
                {
                    "filename": c.source.filename,
                    "page": c.location.page,
                    "doc_hash": c.source.document_version,
                }
                for c in event.citations
            ]
        elif isinstance(event, TurnMetricsReported):
            answer_source = event.answer_source
            cost_usd = event.estimated_cost_usd

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "answer": "".join(parts).strip(),
        "citations": citations,
        "answer_source": answer_source or "rag",
        "elapsed_ms": elapsed_ms,
        "cost_usd": cost_usd if cost_usd is not None else 0.0,
    }


def _verify_stale_invalidation_rollback(db_engine: Any) -> dict[str, Any]:
    """Simulate document replacement inside a rolled-back transaction and prove 0% stale exposure."""
    t0 = time.perf_counter()
    with db_engine.connect() as conn:
        tx = conn.begin()
        try:
            session = Session(bind=conn)
            target = session.execute(
                text(
                    """
                    SELECT id, document_id, doc_hash, display_name
                    FROM rag.medicine_cards
                    WHERE collection = :collection
                      AND status = 'reviewed'
                    ORDER BY id ASC
                    LIMIT 1
                    """
                ),
                {"collection": settings.vector_collection},
            ).mappings().first()
            if target is None:
                return {"verified": False, "reason": "no_reviewed_cards"}

            invalidated_count = invalidate_medicine_cards_for_document(
                session,
                collection=settings.vector_collection,
                document_id=int(target["document_id"]),
                doc_hash=str(target["doc_hash"]),
            )
            still_live_cards = session.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM rag.medicine_cards
                    WHERE id = :card_id AND status = 'reviewed'
                    """
                ),
                {"card_id": int(target["id"])},
            ).scalar_one()
            still_live_fields = session.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM rag.medicine_card_fields
                    WHERE card_id = :card_id AND status = 'reviewed'
                    """
                ),
                {"card_id": int(target["id"])},
            ).scalar_one()

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {
                "verified": invalidated_count == 1 and still_live_cards == 0 and still_live_fields == 0,
                "tested_card": str(target["display_name"]),
                "invalidated_cards": int(invalidated_count),
                "stale_cards_exposed": int(still_live_cards),
                "stale_fields_exposed": int(still_live_fields),
                "invalidation_tx_ms": elapsed_ms,
            }
        finally:
            tx.rollback()


async def run_cards_benchmark(
    *,
    dataset_path: Path = DEFAULT_CARDS_BENCHMARK_PATH,
) -> dict[str, Any]:
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    db_engine = engine()
    pg_engine = vector_engine()
    embedding_service = create_embedding_service()
    vector_store = create_vector_store(engine=pg_engine, embedding_service=embedding_service)
    model = create_model()
    router_model = create_router_model()

    cards_chat = create_chat_service(
        model=model,
        router_model=router_model,
        vector_store=vector_store,
        metadata_engine=db_engine,
        retrieval_mode="hybrid_rerank",
        use_cache=False,
        use_medicine_cards=True,
    )
    rag_chat = create_chat_service(
        model=model,
        router_model=router_model,
        vector_store=vector_store,
        metadata_engine=db_engine,
        retrieval_mode="hybrid_rerank",
        use_cache=False,
        use_medicine_cards=False,
    )

    exact_cases = [c for c in cases if c["slice"] == "exact_fact"]
    ambig_cases = [c for c in cases if c["slice"] == "ambiguous_presentation"]
    fallback_cases = [c for c in cases if c["slice"] == "missing_field_fallback"]

    cards_exact_rows: list[dict[str, Any]] = []
    rag_exact_rows: list[dict[str, Any]] = []

    for case in exact_cases:
        q = str(case["question"])
        exp_file = str(case["expected_filename"])
        exp_pages = {int(p) for p in case["expected_pages"]}
        req_groups = case["required_fact_groups"]

        c_res = await _run_turn(cards_chat, q)
        r_res = await _run_turn(rag_chat, q)

        for bucket, res in ((cards_exact_rows, c_res), (rag_exact_rows, r_res)):
            fact_ok = _matches_requirement_groups(res["answer"], req_groups)
            page_ok = any(
                cit["filename"] == exp_file and int(cit["page"]) in exp_pages
                for cit in res["citations"]
            )
            bucket.append(
                {
                    "case_id": case["case_id"],
                    "answer_source": res["answer_source"],
                    "exact_fact_match": fact_ok,
                    "correct_page_cited": page_ok,
                    "unsupported_exact_fact": not (fact_ok and page_ok),
                    "elapsed_ms": res["elapsed_ms"],
                    "cost_usd": res["cost_usd"],
                    "cited_pages": [(c["filename"], c["page"]) for c in res["citations"][:3]],
                }
            )

    ambig_rows: list[dict[str, Any]] = []
    for case in ambig_cases:
        res = await _run_turn(cards_chat, str(case["question"]))
        norm_ans = normalize_text(res["answer"])
        asked_clarification = (
            res["answer_source"] == "medicine_card"
            and ("mas de una presentacion" in norm_ans or "concentracion" in norm_ans)
        )
        ambig_rows.append(
            {
                "case_id": case["case_id"],
                "asked_clarification": asked_clarification,
                "elapsed_ms": res["elapsed_ms"],
            }
        )

    fallback_rows: list[dict[str, Any]] = []
    for case in fallback_cases:
        res = await _run_turn(cards_chat, str(case["question"]))
        fell_back_to_rag = res["answer_source"] != "medicine_card"
        fact_ok = _matches_requirement_groups(res["answer"], case.get("required_fact_groups", []))
        fallback_rows.append(
            {
                "case_id": case["case_id"],
                "fell_back_to_rag": fell_back_to_rag,
                "fact_ok": fact_ok,
                "elapsed_ms": res["elapsed_ms"],
            }
        )

    def _agg(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        exact_n = sum(1 for r in rows if r["exact_fact_match"])
        page_n = sum(1 for r in rows if r["correct_page_cited"])
        unsup_n = sum(1 for r in rows if r["unsupported_exact_fact"])
        times = [float(r["elapsed_ms"]) for r in rows]
        total_cost = round(sum(float(r["cost_usd"]) for r in rows), 6)
        return {
            "n": n,
            "exact_fact_accuracy": round(exact_n / n, 4) if n else None,
            "correct_page_citation_rate": round(page_n / n, 4) if n else None,
            "unsupported_facts_per_100": round((unsup_n / n) * 100.0, 1) if n else None,
            "p50_ms": _percentile(times, 50),
            "p95_ms": _percentile(times, 95),
            "total_cost_usd": total_cost,
            "details": rows,
        }

    stale_test = _verify_stale_invalidation_rollback(db_engine)
    report = {
        "medicine_card_path": _agg(cards_exact_rows),
        "ordinary_rag_path": _agg(rag_exact_rows),
        "ambiguous_presentation_guard": {
            "n": len(ambig_rows),
            "clarification_rate": round(
                sum(1 for r in ambig_rows if r["asked_clarification"]) / len(ambig_rows), 4
            )
            if ambig_rows
            else None,
            "details": ambig_rows,
        },
        "missing_field_fallback": {
            "n": len(fallback_rows),
            "fallback_rate": round(
                sum(1 for r in fallback_rows if r["fell_back_to_rag"]) / len(fallback_rows), 4
            )
            if fallback_rows
            else None,
            "details": fallback_rows,
        },
        "stale_invalidation_check": stale_test,
    }
    print("\n=== DIGEMID Structured Per-Medicine Cards Benchmark ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Benchmark structured medicine cards vs ordinary RAG.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_CARDS_BENCHMARK_PATH)
    args = parser.parse_args()
    asyncio.run(run_cards_benchmark(dataset_path=args.dataset))


if __name__ == "__main__":
    main()
