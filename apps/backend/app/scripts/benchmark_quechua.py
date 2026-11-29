"""Cross-lingual Southern Quechua (Cusco-Collao) & plain-language benchmark (#8)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path
import time
from typing import Any

from langchain_core.messages import HumanMessage

from app.db import engine, vector_engine
from app.dependencies.chat import create_chat_service
from app.infraestructure.embeddings import create_embedding_service
from app.infraestructure.llm import create_judge_model, create_model, create_router_model
from app.infraestructure.vector_store import create_vector_store
from app.schemas.chat_events import CitationsAvailable, TextDelta, TurnMetricsReported
from app.services.language_mode import (
    QUECHUA_DIALECT_LABEL,
    LanguageModeService,
)
from app.services.medicine_card_store import normalize_text

DEFAULT_QUECHUA_BENCHMARK_PATH = (
    Path(__file__).resolve().parents[2]
    / "evals"
    / "digemid_quechua_benchmark.json"
)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


def _score_retrieval(docs: list[Any], expected_filename: str, expected_pages: list[int]) -> dict[str, Any]:
    top5 = docs[:5]
    doc_hit = any(d.metadata.get("filename") == expected_filename for d in top5)
    page_hit = any(
        d.metadata.get("filename") == expected_filename
        and (int(d.metadata.get("page", -1)) + 1) in expected_pages
        for d in top5
    )
    rr = 0.0
    for idx, d in enumerate(top5, start=1):
        if (
            d.metadata.get("filename") == expected_filename
            and (int(d.metadata.get("page", -1)) + 1) in expected_pages
        ):
            rr = 1.0 / idx
            break
    return {"doc_r5": doc_hit, "page_r5": page_hit, "mrr": rr}


async def _run_answer_turn(
    chat_service: Any,
    question: str,
    *,
    language: str,
    reading_level: str,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    first_ms: float | None = None
    parts: list[str] = []
    citations: list[dict[str, Any]] = []
    rewritten_query: str | None = None
    cost_usd: float = 0.0

    async for ev in chat_service.stream(
        [HumanMessage(content=question)],
        language=language,
        reading_level=reading_level,
    ):
        if isinstance(ev, CitationsAvailable):
            citations = [
                {"filename": c.source.filename, "page": c.location.page, "label": c.label}
                for c in ev.citations
            ]
        elif isinstance(ev, TextDelta):
            parts.append(ev.text)
            if first_ms is None:
                first_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        elif isinstance(ev, TurnMetricsReported):
            rewritten_query = ev.rewritten_query
            cost_usd = ev.estimated_cost_usd or 0.0

    total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "answer": "".join(parts).strip(),
        "citations": citations,
        "rewritten_query": rewritten_query,
        "first_token_ms": first_ms or total_ms,
        "total_ms": total_ms,
        "cost_usd": cost_usd,
    }


async def run_quechua_benchmark(
    *,
    dataset_path: Path = DEFAULT_QUECHUA_BENCHMARK_PATH,
) -> dict[str, Any]:
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    db_engine = engine()
    pg_engine = vector_engine()
    embedding_service = create_embedding_service()
    vector_store = create_vector_store(engine=pg_engine, embedding_service=embedding_service)
    model = create_model()
    router_model = create_router_model()

    chat_service = create_chat_service(
        model=model,
        router_model=router_model,
        vector_store=vector_store,
        metadata_engine=db_engine,
        retrieval_mode="hybrid_rerank",
        use_cache=False,
        use_medicine_cards=False,
        use_comparison=False,
    )
    retriever = chat_service._document_retriever
    lang_service = LanguageModeService(model=create_judge_model())

    es_ret_scores: list[dict[str, Any]] = []
    qu_direct_scores: list[dict[str, Any]] = []
    qu_rewrite_scores: list[dict[str, Any]] = []
    rewrite_latencies: list[float] = []

    plain_answer_rows: list[dict[str, Any]] = []
    quz_answer_rows: list[dict[str, Any]] = []

    for case in cases:
        es_q = str(case["spanish_question"])
        qu_q = str(case["quechua_question"])
        exp_fn = str(case["expected_filename"])
        exp_pages = [int(p) for p in case["expected_pages"]]

        # 1. Spanish baseline retrieval
        es_docs = await retriever.ainvoke(es_q)
        es_ret_scores.append({"case_id": case["case_id"], **_score_retrieval(es_docs, exp_fn, exp_pages)})

        # 2. Direct Quechua retrieval (NO rewrite — measures cross-lingual retrieval gap)
        qu_direct_docs = await retriever.ainvoke(qu_q)
        qu_direct_scores.append(
            {"case_id": case["case_id"], **_score_retrieval(qu_direct_docs, exp_fn, exp_pages)}
        )

        # 3. Quechua -> Spanish clinical rewrite retrieval
        t_rw = time.perf_counter()
        rw = await lang_service.rewrite_to_spanish(qu_q, force=True)
        rewrite_latencies.append(round((time.perf_counter() - t_rw) * 1000.0, 1))
        qu_rw_docs = await retriever.ainvoke(rw.spanish_query)
        qu_rewrite_scores.append(
            {
                "case_id": case["case_id"],
                "rewritten_spanish": rw.spanish_query,
                **_score_retrieval(qu_rw_docs, exp_fn, exp_pages),
            }
        )

        # 4. Plain-Spanish answer preservation check
        plain_res = await _run_answer_turn(chat_service, es_q, language="es", reading_level="plain")
        plain_norm = normalize_text(plain_res["answer"])
        plain_num_ok = any(normalize_text(tok) in plain_norm for tok in case["required_numbers"])
        plain_qual_ok = any(normalize_text(tok) in plain_norm for tok in case["required_qualifiers"])
        plain_cit_ok = "[s" in plain_norm and any(
            c["filename"] == exp_fn and int(c["page"]) in exp_pages for c in plain_res["citations"]
        )
        plain_answer_rows.append(
            {
                "case_id": case["case_id"],
                "numeric_preserved": plain_num_ok,
                "qualifier_preserved": plain_qual_ok,
                "cited_page_ok": plain_cit_ok,
                "first_token_ms": plain_res["first_token_ms"],
                "total_ms": plain_res["total_ms"],
            }
        )

        # 5. Quechua Sureño end-to-end answer preservation check
        quz_res = await _run_answer_turn(chat_service, qu_q, language="quz", reading_level="standard")
        quz_norm = normalize_text(quz_res["answer"])
        quz_num_ok = any(normalize_text(tok) in quz_norm for tok in case["required_numbers"])
        quz_qual_ok = any(normalize_text(tok) in quz_norm for tok in case["required_qualifiers"])
        quz_cit_ok = "[s" in quz_norm and any(
            c["filename"] == exp_fn and int(c["page"]) in exp_pages for c in quz_res["citations"]
        )
        has_spanish_ref = "referencia" in quz_norm or "digemid" in quz_norm
        quz_answer_rows.append(
            {
                "case_id": case["case_id"],
                "numeric_preserved": quz_num_ok,
                "qualifier_preserved": quz_qual_ok,
                "cited_page_ok": quz_cit_ok,
                "has_spanish_reference": has_spanish_ref,
                "first_token_ms": quz_res["first_token_ms"],
                "total_ms": quz_res["total_ms"],
            }
        )

    n = len(cases)

    def _agg_ret(rows: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "n": n,
            "doc_r5": round(sum(r["doc_r5"] for r in rows) / n, 4),
            "page_r5": round(sum(r["page_r5"] for r in rows) / n, 4),
            "mrr": round(sum(r["mrr"] for r in rows) / n, 4),
        }

    report = {
        "dialect_evaluated": QUECHUA_DIALECT_LABEL,
        "paired_cases_n": n,
        "retrieval_comparison": {
            "spanish_baseline": _agg_ret(es_ret_scores),
            "quechua_direct_no_rewrite": _agg_ret(qu_direct_scores),
            "quechua_with_spanish_rewrite": {
                **_agg_ret(qu_rewrite_scores),
                "p50_rewrite_ms": _percentile(rewrite_latencies, 50),
                "p95_rewrite_ms": _percentile(rewrite_latencies, 95),
            },
        },
        "plain_spanish_answers": {
            "n": n,
            "numeric_preservation_rate": round(sum(r["numeric_preserved"] for r in plain_answer_rows) / n, 4),
            "qualifier_preservation_rate": round(sum(r["qualifier_preserved"] for r in plain_answer_rows) / n, 4),
            "cited_page_rate": round(sum(r["cited_page_ok"] for r in plain_answer_rows) / n, 4),
            "p50_first_token_ms": _percentile([r["first_token_ms"] for r in plain_answer_rows], 50),
            "p95_first_token_ms": _percentile([r["first_token_ms"] for r in plain_answer_rows], 95),
        },
        "quechua_answers": {
            "n": n,
            "numeric_preservation_rate": round(sum(r["numeric_preserved"] for r in quz_answer_rows) / n, 4),
            "qualifier_preservation_rate": round(sum(r["qualifier_preserved"] for r in quz_answer_rows) / n, 4),
            "cited_page_rate": round(sum(r["cited_page_ok"] for r in quz_answer_rows) / n, 4),
            "spanish_reference_rate": round(sum(r["has_spanish_reference"] for r in quz_answer_rows) / n, 4),
            "p50_first_token_ms": _percentile([r["first_token_ms"] for r in quz_answer_rows], 50),
            "p95_first_token_ms": _percentile([r["first_token_ms"] for r in quz_answer_rows], 95),
        },
        "rewrite_details": qu_rewrite_scores,
    }
    print("\n=== DIGEMID Quechua Sureño & Plain-Language Benchmark ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Benchmark Quechua cross-lingual retrieval and plain-language answers.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_QUECHUA_BENCHMARK_PATH)
    args = parser.parse_args()
    asyncio.run(run_quechua_benchmark(dataset_path=args.dataset))


if __name__ == "__main__":
    main()
