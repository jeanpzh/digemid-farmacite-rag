"""Benchmark Medicine Comparison Mode (#6) vs. ordinary hybrid+rerank prose RAG."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path
import time
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from app.db import engine, vector_engine
from app.dependencies.chat import create_chat_service
from app.infraestructure.embeddings import create_embedding_service
from app.infraestructure.llm import create_model, create_router_model
from app.infraestructure.vector_store import create_vector_store
from app.schemas.chat_events import (
    CitationsAvailable,
    ComparisonReady,
    TextDelta,
    TurnMetricsReported,
)
from app.services.medicine_card_store import normalize_text

DEFAULT_COMPARISON_BENCHMARK_PATH = (
    Path(__file__).resolve().parents[2]
    / "evals"
    / "digemid_comparison_benchmark.json"
)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


def _build_messages(case: dict[str, Any]) -> list[BaseMessage]:
    msgs: list[BaseMessage] = []
    for item in case.get("history", []):
        if item["role"] == "human":
            msgs.append(HumanMessage(content=item["content"]))
        else:
            msgs.append(AIMessage(content=item["content"]))
    msgs.append(HumanMessage(content=case["question"]))
    return msgs


async def _run_turn(chat_service: Any, messages: list[BaseMessage]) -> dict[str, Any]:
    t0 = time.perf_counter()
    first_row_ms: float | None = None
    parts: list[str] = []
    citations: list[dict[str, Any]] = []
    comparison: ComparisonReady | None = None
    cost_usd: float = 0.0

    async for event in chat_service.stream(messages):
        if isinstance(event, CitationsAvailable):
            citations = [
                {
                    "label": c.label,
                    "filename": c.source.filename,
                    "doc_hash": c.source.document_version,
                    "page": c.location.page,
                }
                for c in event.citations
            ]
        elif isinstance(event, ComparisonReady):
            comparison = event
            if first_row_ms is None:
                first_row_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        elif isinstance(event, TextDelta):
            parts.append(event.text)
            if first_row_ms is None:
                first_row_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        elif isinstance(event, TurnMetricsReported):
            cost_usd = event.estimated_cost_usd or 0.0

    total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "answer": "".join(parts).strip(),
        "citations": citations,
        "comparison": comparison,
        "first_row_ms": first_row_ms or total_ms,
        "total_ms": total_ms,
        "cost_usd": cost_usd,
    }


def _evaluate_comparison_mode(res: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    comp: ComparisonReady | None = res["comparison"]
    cits_by_label = {c["label"]: c for c in res["citations"]}
    exp_left = case.get("expected_left_filename")
    exp_right = case.get("expected_right_filename")

    if comp is None:
        return {
            "case_id": case["case_id"],
            "slice": case["slice"],
            "both_entities_covered": False,
            "attribution_ok": False,
            "cross_product_misattributions": 0,
            "cited_cells": 0,
            "populated_cells": 0,
            "abstention_ok": False,
            "first_row_ms": res["first_row_ms"],
            "total_ms": res["total_ms"],
            "cost_usd": res["cost_usd"],
        }

    left_ok = comp.left.filename == exp_left if exp_left else comp.left.source_mode == "unresolved"
    right_ok = comp.right.filename == exp_right if exp_right else comp.right.source_mode == "unresolved"

    cross_errors = 0
    cited_cells = 0
    populated_cells = 0
    left_texts: list[str] = []
    right_texts: list[str] = []

    for row in comp.rows:
        for side, cell, prod in (("left", row.left, comp.left), ("right", row.right, comp.right)):
            if cell.status == "cited":
                populated_cells += 1
                if side == "left":
                    left_texts.append(f"{cell.value} {cell.qualifier or ''}")
                else:
                    right_texts.append(f"{cell.value} {cell.qualifier or ''}")
                cit = cits_by_label.get(cell.citation_label or "")
                if cit is not None:
                    cited_cells += 1
                    if prod.doc_hash and cit["doc_hash"] != prod.doc_hash:
                        cross_errors += 1

    left_norm = normalize_text(" ".join(left_texts))
    right_norm = normalize_text(" ".join(right_texts))
    req_l = case.get("required_left_terms") or []
    req_r = case.get("required_right_terms") or []
    left_fact_ok = (not req_l) or any(normalize_text(t) in left_norm for t in req_l)
    right_fact_ok = (not req_r) or any(normalize_text(t) in right_norm for t in req_r)

    abstention_ok = True
    if case["slice"] == "missing_product":
        abstention_ok = comp.right.source_mode == "unresolved" and all(
            r.right.status == "unavailable" for r in comp.rows
        )

    return {
        "case_id": case["case_id"],
        "slice": case["slice"],
        "both_entities_covered": left_ok and right_ok,
        "attribution_ok": left_ok and right_ok and cross_errors == 0 and left_fact_ok and right_fact_ok,
        "cross_product_misattributions": cross_errors,
        "cited_cells": cited_cells,
        "populated_cells": populated_cells,
        "abstention_ok": abstention_ok,
        "first_row_ms": res["first_row_ms"],
        "total_ms": res["total_ms"],
        "cost_usd": res["cost_usd"],
    }


def _evaluate_prose_baseline(res: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    cited_files = {c["filename"] for c in res["citations"]}
    exp_left = case.get("expected_left_filename")
    exp_right = case.get("expected_right_filename")
    ans_norm = normalize_text(res["answer"])

    left_cov = (exp_left in cited_files) if exp_left else True
    right_cov = (exp_right in cited_files) if exp_right else True

    req_l = case.get("required_left_terms") or []
    req_r = case.get("required_right_terms") or []
    left_fact_ok = (not req_l) or any(normalize_text(t) in ans_norm for t in req_l)
    right_fact_ok = (not req_r) or any(normalize_text(t) in ans_norm for t in req_r)

    abstention_ok = True
    if case["slice"] == "missing_product":
        abstention_ok = any(
            phrase in ans_norm
            for phrase in ("no se encontr", "no encontre", "no hay evidencia", "no dispone", "no aparece", "no esta disponible", "no figura")
        )

    return {
        "case_id": case["case_id"],
        "slice": case["slice"],
        "both_entities_covered": left_cov and right_cov,
        "attribution_ok": left_cov and right_cov and left_fact_ok and right_fact_ok and abstention_ok,
        "abstention_ok": abstention_ok,
        "first_row_ms": res["first_row_ms"],
        "total_ms": res["total_ms"],
        "cost_usd": res["cost_usd"],
        "cited_files": sorted(cited_files),
    }


async def run_comparison_benchmark(
    *,
    dataset_path: Path = DEFAULT_COMPARISON_BENCHMARK_PATH,
) -> dict[str, Any]:
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    db_engine = engine()
    pg_engine = vector_engine()
    embedding_service = create_embedding_service()
    vector_store = create_vector_store(engine=pg_engine, embedding_service=embedding_service)
    model = create_model()
    router_model = create_router_model()

    comp_chat = create_chat_service(
        model=model,
        router_model=router_model,
        vector_store=vector_store,
        metadata_engine=db_engine,
        retrieval_mode="hybrid_rerank",
        use_cache=False,
        use_medicine_cards=True,
        use_comparison=True,
    )
    prose_chat = create_chat_service(
        model=model,
        router_model=router_model,
        vector_store=vector_store,
        metadata_engine=db_engine,
        retrieval_mode="hybrid_rerank",
        use_cache=False,
        use_medicine_cards=False,
        use_comparison=False,
    )

    comp_rows: list[dict[str, Any]] = []
    prose_rows: list[dict[str, Any]] = []

    for case in cases:
        msgs = _build_messages(case)
        c_res = await _run_turn(comp_chat, msgs)
        p_res = await _run_turn(prose_chat, msgs)
        comp_rows.append(_evaluate_comparison_mode(c_res, case))
        prose_rows.append(_evaluate_prose_baseline(p_res, case))

    n = len(cases)
    total_pop = sum(r["populated_cells"] for r in comp_rows)
    total_cited = sum(r["cited_cells"] for r in comp_rows)

    report = {
        "cases_n": n,
        "comparison_mode": {
            "entity_evidence_coverage": round(sum(r["both_entities_covered"] for r in comp_rows) / n, 4),
            "source_attribution_accuracy": round(sum(r["attribution_ok"] for r in comp_rows) / n, 4),
            "cross_product_misattributions": sum(r["cross_product_misattributions"] for r in comp_rows),
            "cited_cell_rate": round(total_cited / total_pop, 4) if total_pop else 1.0,
            "missing_product_abstention_rate": round(
                sum(r["abstention_ok"] for r in comp_rows if r["slice"] == "missing_product")
                / max(1, sum(1 for r in comp_rows if r["slice"] == "missing_product")),
                4,
            ),
            "p50_first_row_ms": _percentile([r["first_row_ms"] for r in comp_rows], 50),
            "p95_first_row_ms": _percentile([r["first_row_ms"] for r in comp_rows], 95),
            "total_cost_usd": round(sum(r["cost_usd"] for r in comp_rows), 6),
            "details": comp_rows,
        },
        "baseline_prose_rag": {
            "entity_evidence_coverage": round(sum(r["both_entities_covered"] for r in prose_rows) / n, 4),
            "source_attribution_accuracy": round(sum(r["attribution_ok"] for r in prose_rows) / n, 4),
            "missing_product_abstention_rate": round(
                sum(r["abstention_ok"] for r in prose_rows if r["slice"] == "missing_product")
                / max(1, sum(1 for r in prose_rows if r["slice"] == "missing_product")),
                4,
            ),
            "p50_total_ms": _percentile([r["total_ms"] for r in prose_rows], 50),
            "p95_total_ms": _percentile([r["total_ms"] for r in prose_rows], 95),
            "total_cost_usd": round(sum(r["cost_usd"] for r in prose_rows), 6),
            "details": prose_rows,
        },
    }
    print("\n=== DIGEMID Medicine Comparison Mode Benchmark ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Benchmark Medicine Comparison Mode vs prose RAG.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_COMPARISON_BENCHMARK_PATH)
    args = parser.parse_args()
    asyncio.run(run_comparison_benchmark(dataset_path=args.dataset))


if __name__ == "__main__":
    main()
