"""Benchmark vector vs. hybrid RRF vs. hybrid + Bedrock reranker on DIGEMID (#2)."""

from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict
import json
import logging
from pathlib import Path
import time
from typing import Any

from langchain_postgres import PGEngine, PGVectorStore

from app.db import _database_url, engine
from app.infraestructure.embeddings import create_embedding_service
from app.infraestructure.llm import create_router_model
from app.services._multiquery_retriever import MultiqueryRetriever
from app.services.lexical_retriever import LexicalRetriever
from app.services.query_generator import QueryGenerator
from app.services.query_router import QueryRouter
from app.services.reranker import BedrockReranker
from app.services.turn_metrics import PER_REQUEST_PRICES_USD, StageClock, current_clock
from app.services.vector_retriever import VectorRetriever
from app.settings import RetrievalMode, settings

logger = logging.getLogger(__name__)

DEFAULT_BENCHMARK_PATH = (
    Path(__file__).resolve().parents[2] / "evals" / "digemid_retrieval_benchmark.json"
)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)


def _doc_page_1based(doc) -> int | None:
    page = doc.metadata.get("page")
    if isinstance(page, int):
        return page + 1
    return None


def score_retrieval_case(case: dict[str, Any], documents: list[Any], *, top_k: int = 5) -> dict[str, Any]:
    top_docs = documents[:top_k]
    top_pages = [
        {
            "filename": str(doc.metadata.get("filename") or "unknown"),
            "page": _doc_page_1based(doc),
        }
        for doc in top_docs
    ]

    if case.get("expected_empty"):
        refusal_ok = len(documents) == 0
        return {
            "case_id": case["case_id"],
            "slice": case["slice"],
            "split": case.get("split", "all"),
            "expected_empty": True,
            "refusal_ok": refusal_ok,
            "doc_recall_at_5": None,
            "page_recall_at_5": None,
            "mrr": None,
            "top_5": top_pages,
        }

    expected_files = set(case.get("expected_filenames", []))
    expected_pages = set(case.get("expected_pages", []))

    doc_hit = False
    page_hit = False
    rr = 0.0
    for rank, item in enumerate(top_pages, start=1):
        file_matches = item["filename"] in expected_files
        page_matches = file_matches and (
            not expected_pages or item["page"] in expected_pages
        )
        if file_matches:
            doc_hit = True
        if page_matches:
            page_hit = True
            if rr == 0.0:
                rr = 1.0 / rank

    return {
        "case_id": case["case_id"],
        "slice": case["slice"],
        "split": case.get("split", "all"),
        "expected_empty": False,
        "refusal_ok": None,
        "doc_recall_at_5": 1.0 if doc_hit else 0.0,
        "page_recall_at_5": 1.0 if page_hit else 0.0,
        "mrr": round(rr, 4),
        "top_5": top_pages,
    }


def summarize_strategy(
    mode: str,
    case_rows: list[dict[str, Any]],
    *,
    reranker: BedrockReranker | None = None,
) -> dict[str, Any]:
    by_slice: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in case_rows:
        by_slice[row["slice"]].append(row)

    slice_summary: dict[str, dict[str, Any]] = {}
    for slice_name, rows in sorted(by_slice.items()):
        in_domain = [r for r in rows if not r["expected_empty"]]
        ood = [r for r in rows if r["expected_empty"]]
        slice_summary[slice_name] = {
            "n": len(rows),
            "doc_recall_at_5": _mean([r["doc_recall_at_5"] for r in in_domain if r["doc_recall_at_5"] is not None]),
            "page_recall_at_5": _mean([r["page_recall_at_5"] for r in in_domain if r["page_recall_at_5"] is not None]),
            "mrr": _mean([r["mrr"] for r in in_domain if r["mrr"] is not None]),
            "refusal_accuracy": _mean([1.0 if r["refusal_ok"] else 0.0 for r in ood]) if ood else None,
        }

    in_domain_all = [r for r in case_rows if not r["expected_empty"]]
    ood_all = [r for r in case_rows if r["expected_empty"]]

    total_ms = [r["durations_ms"]["total"] for r in case_rows if "total" in r["durations_ms"]]
    vec_ms = [r["durations_ms"]["pgvector"] for r in case_rows if "pgvector" in r["durations_ms"]]
    lex_ms = [r["durations_ms"]["lexical"] for r in case_rows if "lexical" in r["durations_ms"]]
    rerank_ms = [r["durations_ms"]["rerank"] for r in case_rows if "rerank" in r["durations_ms"]]

    rerank_cost_per_1k = None
    fallback_rate = None
    if reranker is not None:
        unit_price = PER_REQUEST_PRICES_USD.get(("bedrock", reranker.model_id))
        if unit_price is not None:
            rerank_cost_per_1k = round(unit_price * 1000.0, 2)
        fallback_rate = round(reranker.fallback_rate, 4)

    return {
        "mode": mode,
        "sample_count": len(case_rows),
        "in_domain_n": len(in_domain_all),
        "doc_recall_at_5": _mean([r["doc_recall_at_5"] for r in in_domain_all if r["doc_recall_at_5"] is not None]),
        "page_recall_at_5": _mean([r["page_recall_at_5"] for r in in_domain_all if r["page_recall_at_5"] is not None]),
        "mrr": _mean([r["mrr"] for r in in_domain_all if r["mrr"] is not None]),
        "refusal_accuracy": _mean([1.0 if r["refusal_ok"] else 0.0 for r in ood_all]) if ood_all else None,
        "p95_total_ms": _percentile(total_ms, 95),
        "p95_vector_ms": _percentile(vec_ms, 95),
        "p95_lexical_ms": _percentile(lex_ms, 95),
        "p95_rerank_ms": _percentile(rerank_ms, 95),
        "rerank_cost_per_1k_usd": rerank_cost_per_1k,
        "rerank_fallback_rate": fallback_rate,
        "slices": slice_summary,
    }


async def run_benchmark(
    *,
    dataset_path: Path = DEFAULT_BENCHMARK_PATH,
    modes: tuple[RetrievalMode, ...] = ("vector", "hybrid", "hybrid_rerank"),
    split: str = "all",
    use_router: bool = True,
    output_json: Path | None = None,
) -> dict[str, Any]:
    raw_cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = [c for c in raw_cases if split == "all" or c.get("split") == split]

    embedding_service = create_embedding_service()
    router_model = create_router_model() if use_router else None
    metadata_engine = engine()

    pg_engine = PGEngine.from_connection_string(
        url=_database_url(),
        pool_size=settings.db_pool_max_size,
        max_overflow=0,
    )
    try:
        vector_store = await PGVectorStore.create(
            engine=pg_engine,
            embedding_service=embedding_service,
            schema_name=settings.schema_name,
            table_name=settings.table_name,
            metadata_columns=list(settings.metadata_columns),
        )
        shared_router = QueryRouter(model=router_model) if router_model is not None else None
        shared_generator = QueryGenerator(model=router_model) if router_model is not None else None
        shared_lexical = LexicalRetriever(
            db_engine=metadata_engine,
            collection=settings.vector_collection,
            k=settings.hybrid_candidate_limit,
        )

        # Warm metadata cache & embeddings pool.
        warm_vec = VectorRetriever(
            vector_store,
            k=settings.hybrid_candidate_limit,
            collection=settings.vector_collection,
            metadata_engine=metadata_engine,
        )
        await warm_vec.retrieve_with_scores(["paracetamol 500 mg"])
        await shared_lexical.retrieve_with_scores(["paracetamol 500 mg"])

        report: dict[str, Any] = {
            "dataset": dataset_path.name,
            "split": split,
            "sample_count": len(cases),
            "max_results": settings.retrieval_max_results,
            "shortlist_size": settings.reranker_shortlist_size,
            "reranker_model": settings.reranker_model,
            "reranker_region": settings.reranker_region,
            "strategies": {},
            "cases": {},
        }

        for mode in modes:
            reranker = (
                BedrockReranker(
                    model_id=settings.reranker_model,
                    region_name=settings.reranker_region,
                    shortlist_size=settings.reranker_shortlist_size,
                    timeout_seconds=settings.reranker_timeout_seconds,
                    credentials_profile_name=settings.aws_profile,
                )
                if mode == "hybrid_rerank"
                else None
            )
            vec_retriever = VectorRetriever(
                vector_store,
                k=settings.hybrid_candidate_limit if mode != "vector" else 5,
                collection=settings.vector_collection,
                metadata_engine=metadata_engine,
            )
            # Reuse warmed published cache.
            vec_retriever._metadata_cache = dict(warm_vec._metadata_cache)
            vec_retriever._collection_cache_expires_at = warm_vec._collection_cache_expires_at

            retriever = MultiqueryRetriever(
                vector_retriever=vec_retriever,
                lexical_retriever=shared_lexical if mode != "vector" else None,
                reranker=reranker,
                query_router=shared_router,
                queries_generator=shared_generator,
                retrieval_mode=mode,
                rrf_k=settings.hybrid_rrf_k,
                candidate_limit=settings.hybrid_candidate_limit,
                reranker_shortlist_size=settings.reranker_shortlist_size,
                max_distance=settings.retrieval_max_distance,
                min_results=settings.retrieval_min_results,
                max_results=settings.retrieval_max_results,
                expansion_max_queries=settings.retrieval_expansion_max_queries,
            )

            rows: list[dict[str, Any]] = []
            for case in cases:
                clock = StageClock()
                token = current_clock.set(clock)
                t0 = time.perf_counter()
                try:
                    docs = await retriever.ainvoke(str(case["question"]))
                finally:
                    total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    current_clock.reset(token)

                scored = score_retrieval_case(case, docs, top_k=5)
                durations = {k: round(v, 1) for k, v in clock.durations_ms.items()}
                durations["total"] = total_ms
                scored["durations_ms"] = durations
                rows.append(scored)

            summary = summarize_strategy(mode, rows, reranker=reranker)
            report["strategies"][mode] = summary
            report["cases"][mode] = rows

        if output_json is not None:
            output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

        _print_summary(report)
        return report
    finally:
        await pg_engine.close()


def _print_summary(report: dict[str, Any]) -> None:
    print(f"\n=== DIGEMID Retrieval Benchmark ({report['dataset']}, split={report['split']}, n={report['sample_count']}) ===")
    header = (
        f"{'Mode':<15} {'DocR@5':>7} {'PageR@5':>8} {'MRR':>7} {'Refusal':>8} "
        f"{'p95 Tot':>9} {'p95 Vec':>9} {'p95 Lex':>9} {'p95 Rrk':>9} {'$/1k':>6} {'Fallb':>6}"
    )
    print(header)
    print("-" * len(header))
    for mode, s in report["strategies"].items():
        fmt_pct = lambda v: f"{v*100:6.1f}%" if v is not None else "      -"
        fmt_ms = lambda v: f"{v:7.1f}ms" if v is not None else "        -"
        fmt_f = lambda v: f"{v:7.3f}" if v is not None else "      -"
        fmt_cost = lambda v: f"${v:5.2f}" if v is not None else "     -"
        print(
            f"{mode:<15} {fmt_pct(s['doc_recall_at_5']):>7} {fmt_pct(s['page_recall_at_5']):>8} "
            f"{fmt_f(s['mrr']):>7} {fmt_pct(s['refusal_accuracy']):>8} "
            f"{fmt_ms(s['p95_total_ms']):>9} {fmt_ms(s['p95_vector_ms']):>9} "
            f"{fmt_ms(s['p95_lexical_ms']):>9} {fmt_ms(s['p95_rerank_ms']):>9} "
            f"{fmt_cost(s['rerank_cost_per_1k_usd']):>6} {fmt_pct(s['rerank_fallback_rate']):>6}"
        )

    print("\n--- Per-slice breakdown ---")
    for mode, s in report["strategies"].items():
        print(f"\n[{mode}]")
        for slice_name, metrics in s["slices"].items():
            print(
                f"  {slice_name:<22} n={metrics['n']:<2} "
                f"DocR@5={metrics['doc_recall_at_5']} "
                f"PageR@5={metrics['page_recall_at_5']} "
                f"MRR={metrics['mrr']} "
                f"Refusal={metrics['refusal_accuracy']}"
            )


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(
        description="Benchmark vector, hybrid RRF, and hybrid+rerank retrieval on DIGEMID."
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_BENCHMARK_PATH)
    parser.add_argument("--split", choices=("all", "dev", "held_out"), default="all")
    parser.add_argument(
        "--modes",
        nargs="+",
        choices=("vector", "hybrid", "hybrid_rerank"),
        default=["vector", "hybrid", "hybrid_rerank"],
    )
    parser.add_argument("--no-router", action="store_true", help="Skip LLM query router to isolate raw retrieval")
    parser.add_argument("--output-json", type=Path, default=None)
    args = parser.parse_args()
    asyncio.run(
        run_benchmark(
            dataset_path=args.dataset,
            modes=tuple(args.modes),
            split=args.split,
            use_router=not args.no_router,
            output_json=args.output_json,
        )
    )


if __name__ == "__main__":
    main()
