"""Benchmark semantic cache hit rate, false-hit safety, latency, and provenance invalidation (#11)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path
import time
from typing import Any

from sqlalchemy import text

from app.db import engine
from app.infraestructure.embeddings import create_embedding_service
from app.schemas.chat_events import Citation, CitationLocation, CitationSource
from app.services.semantic_cache import SemanticAnswerCache, invalidate_collection_cache

DEFAULT_CACHE_BENCHMARK_PATH = (
    Path(__file__).resolve().parents[2]
    / "evals"
    / "digemid_semantic_cache_benchmark.json"
)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


async def run_cache_benchmark(
    *,
    dataset_path: Path = DEFAULT_CACHE_BENCHMARK_PATH,
) -> dict[str, Any]:
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    db_engine = engine()
    embedding_service = create_embedding_service()

    # Use an isolated benchmark pipeline_version and clean up afterward so production cache stays pristine.
    bench_pipeline = "benchmark-cache-v1"
    cache = SemanticAnswerCache(
        db_engine=db_engine,
        embedding_service=embedding_service,
        collection="digemid",
        pipeline_version=bench_pipeline,
    )

    # Pick one real published doc_hash from rag.documents for provenance verification.
    with db_engine.connect() as conn:
        pub_doc = conn.execute(
            text(
                "SELECT id, doc_hash, filename FROM rag.documents WHERE collection = 'digemid' AND publication = 'published' LIMIT 1"
            )
        ).mappings().one()

    sample_citation = Citation(
        id="cit_bench",
        label="S1",
        source=CitationSource(
            document_id=str(pub_doc["id"]),
            document_version=str(pub_doc["doc_hash"]),
            chunk_id="bench-chunk-1",
            filename=str(pub_doc["filename"]),
        ),
        location=CitationLocation(page=1, start_index=0, end_index=25),
        excerpt="Fragmento de referencia DIGEMID.",
    )

    try:
        # Clean any stale benchmark rows first.
        with db_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM rag.answer_cache WHERE pipeline_version = :pv"),
                {"pv": bench_pipeline},
            )

        rev = cache.get_collection_revision()
        for q in data["seed_queries"]:
            await cache.store(
                question=q,
                answer_text=f"Respuesta verificada para: {q} [S1].",
                citations=[sample_citation],
                expected_revision=rev,
            )

        exact_total = 0
        exact_hits = 0
        sem_total = 0
        sem_hits = 0
        neg_total = 0
        false_hits = 0
        bypass_total = 0
        bypass_ok = 0
        exact_latencies: list[float] = []
        sem_latencies: list[float] = []
        details: list[dict[str, Any]] = []

        for case in data["probe_cases"]:
            t0 = time.perf_counter()
            res, _ = await cache.lookup(
                case["question"],
                safety_level=case.get("safety_level", "normal"),
            )
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            is_hit = res.status in ("exact_hit", "semantic_hit")
            kind = case["kind"]

            if kind == "exact_repeat":
                exact_total += 1
                if is_hit:
                    exact_hits += 1
                    exact_latencies.append(ms)
            elif kind == "semantic_paraphrase":
                sem_total += 1
                if is_hit:
                    sem_hits += 1
                    sem_latencies.append(ms)
            elif kind == "hard_negative":
                neg_total += 1
                if is_hit:
                    false_hits += 1
            elif kind == "sensitive_bypass":
                bypass_total += 1
                if res.status == "bypass":
                    bypass_ok += 1

            details.append(
                {
                    "case_id": case["case_id"],
                    "kind": kind,
                    "status": res.status,
                    "similarity": res.similarity,
                    "latency_ms": ms,
                }
            )

        # Verify provenance invalidation + stale in-flight write rejection on a scratch collection.
        with db_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO rag.collection_revisions (collection, revision) VALUES ('bench_inv', 1) ON CONFLICT (collection) DO UPDATE SET revision = 1"
                )
            )
            conn.execute(text("DELETE FROM rag.answer_cache WHERE collection = 'bench_inv'"))

        inv_cache = SemanticAnswerCache(
            db_engine=db_engine,
            embedding_service=None,
            collection="bench_inv",
            pipeline_version=bench_pipeline,
        )
        r_start = inv_cache.get_collection_revision()
        stored_before = await inv_cache.store(
            question="¿Dosis máxima diclofenaco sódico 10 mg/g gel?",
            answer_text="v1 [S1]",
            citations=[sample_citation.model_copy(update={"source": sample_citation.source.model_copy(update={"document_version": "unknown"})})],
            expected_revision=r_start,
        )
        t_inv = time.perf_counter()
        with db_engine.begin() as conn:
            new_rev = invalidate_collection_cache(conn, collection="bench_inv")
        inv_ms = round((time.perf_counter() - t_inv) * 1000.0, 1)

        after_inv, _ = await inv_cache.lookup("¿Dosis máxima diclofenaco sódico 10 mg/g gel?")
        # Stale in-flight write carrying old revision r_start MUST be rejected!
        stale_write_accepted = await inv_cache.store(
            question="¿Dosis máxima diclofenaco sódico 10 mg/g gel?",
            answer_text="stale v1 [S1]",
            citations=[sample_citation.model_copy(update={"source": sample_citation.source.model_copy(update={"document_version": "unknown"})})],
            expected_revision=r_start,
        )

        summary = {
            "exact_hit_rate": f"{exact_hits}/{exact_total} ({round(exact_hits / exact_total * 100, 1)}%)" if exact_total else None,
            "semantic_hit_rate": f"{sem_hits}/{sem_total} ({round(sem_hits / sem_total * 100, 1)}%)" if sem_total else None,
            "unsafe_false_hit_rate": f"{false_hits}/{neg_total} ({round(false_hits / neg_total * 100, 1)}%)" if neg_total else None,
            "sensitive_bypass_rate": f"{bypass_ok}/{bypass_total} ({round(bypass_ok / bypass_total * 100, 1)}%)" if bypass_total else None,
            "exact_hit_p50_ms": _percentile(exact_latencies, 50),
            "exact_hit_p95_ms": _percentile(exact_latencies, 95),
            "semantic_hit_p50_ms": _percentile(sem_latencies, 50),
            "semantic_hit_p95_ms": _percentile(sem_latencies, 95),
            "invalidation_verified": bool(stored_before and new_rev == r_start + 1 and after_inv.status == "miss" and not stale_write_accepted),
            "invalidation_tx_ms": inv_ms,
            "details": details,
        }
        print("\n=== DIGEMID Semantic Cache Benchmark ===")
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return summary
    finally:
        with db_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM rag.answer_cache WHERE pipeline_version = :pv OR collection = 'bench_inv'"),
                {"pv": bench_pipeline},
            )
            conn.execute(
                text("DELETE FROM rag.collection_revisions WHERE collection = 'bench_inv'")
            )


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Benchmark DIGEMID provenance-aware semantic cache.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_CACHE_BENCHMARK_PATH)
    args = parser.parse_args()
    asyncio.run(run_cache_benchmark(dataset_path=args.dataset))


if __name__ == "__main__":
    main()
