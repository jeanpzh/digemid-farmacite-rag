"""CLI runner that executes the DIGEMID golden dataset and persists RAGAS scores."""

from __future__ import annotations

import argparse
import asyncio
import logging
import subprocess
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_postgres import PGEngine, PGVectorStore

from app.db import _database_url, engine
from app.dependencies.chat import create_chat_service
from app.infraestructure.embeddings import create_embedding_service
from app.infraestructure.llm import create_judge_model, create_model, create_router_model
from app.services.eval_store import EvalStore
from app.services.feedback_store import FeedbackStore
from app.services.golden_evaluation import (
    DEFAULT_DATASET_PATH,
    evaluate_case,
    load_cases,
    summarize_evaluation,
)
from app.services.ragas_evaluator import RagasEvaluator
from app.settings import RetrievalMode, settings

logger = logging.getLogger(__name__)


def _git_sha() -> str | None:
    try:
        output = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return output or None
    except Exception:
        return None


async def run_evaluation(
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    run_name: str | None = None,
    limit: int | None = None,
    retrieval_mode: RetrievalMode | None = None,
    feedback_only: bool = False,
) -> int:
    effective_mode: RetrievalMode = retrieval_mode or settings.retrieval_mode
    metadata_engine = engine()
    if feedback_only:
        cases = FeedbackStore(db_engine=metadata_engine).export_approved_cases()
        if not cases:
            raise ValueError("No approved feedback regression cases found in rag.feedback_drafts")
        dataset_label = "regression_feedback"
    else:
        cases = load_cases(dataset_path)
        dataset_label = dataset_path.stem
    if limit is not None:
        cases = cases[:limit]

    embedding_service = create_embedding_service()
    chat_model = create_model()
    router_model = create_router_model()
    judge_model = create_judge_model()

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
        chat_service = create_chat_service(
            model=chat_model,
            router_model=router_model,
            vector_store=vector_store,
            metadata_engine=metadata_engine,
            retrieval_mode=effective_mode,
            use_cache=False,
        )
        evaluator = RagasEvaluator(
            judge_model=judge_model,
            embedding_service=embedding_service,
            judge_model_name=settings.eval_judge_model,
        )
        store = EvalStore(db_engine=metadata_engine)

        # Warm up pools and collection metadata cache so timings reflect steady state.
        async for _ in chat_service.stream([HumanMessage(content="dosis de paracetamol")]):
            pass

        result_payloads: list[dict[str, Any]] = []
        for idx, case in enumerate(cases, start=1):
            result = await evaluate_case(chat_service, evaluator, case)
            result_payloads.append(result)
            logger.info(
                "[%d/%d] %s (%s) | retrieval=%s ms | F=%s P=%s R=%s Rel=%s Refusal=%s Critical=%s",
                idx,
                len(cases),
                result["case_id"],
                result["category"],
                result["retrieval_ms"],
                result["faithfulness"],
                result["context_precision"],
                result["context_recall"],
                result["response_relevancy"],
                result["passed_refusal"],
                result["critical_facts"],
            )

        # Stored in run metadata: rag.eval_results has no column for it.
        critical_facts = {
            result["case_id"]: checked
            for result in result_payloads
            if (checked := result.pop("critical_facts")) is not None
        }

        run_payload = {
            "name": run_name or f"{settings.chat_provider}-{settings.model_name}",
            "git_sha": _git_sha(),
            "dataset_name": dataset_label,
            "chat_provider": settings.chat_provider,
            "chat_model": settings.model_name,
            "router_model": settings.router_model_name,
            "embedding_model": settings.embedding_model,
            "judge_model": settings.eval_judge_model,
            "sample_count": len(result_payloads),
            **summarize_evaluation(result_payloads),
            "metadata": {
                "critical_facts": critical_facts,
                "retrieval_mode": effective_mode,
                "retrieval_max_distance": settings.retrieval_max_distance,
                "retrieval_min_results": settings.retrieval_min_results,
                "retrieval_max_results": settings.retrieval_max_results,
                "retrieval_expansion_max_queries": settings.retrieval_expansion_max_queries,
                "hybrid_rrf_k": settings.hybrid_rrf_k,
                "hybrid_candidate_limit": settings.hybrid_candidate_limit,
                "reranker_model": settings.reranker_model if effective_mode == "hybrid_rerank" else None,
                "reranker_region": settings.reranker_region if effective_mode == "hybrid_rerank" else None,
                "reranker_shortlist_size": settings.reranker_shortlist_size if effective_mode == "hybrid_rerank" else None,
            },
        }
        run_id = store.save_run(run_payload, result_payloads)
        print(
            f"Saved RAGAS run #{run_id} ({run_payload['name']}): "
            f"samples={run_payload['sample_count']} "
            f"faithfulness={run_payload['avg_faithfulness']} "
            f"precision={run_payload['avg_context_precision']} "
            f"recall={run_payload['avg_context_recall']} "
            f"relevancy={run_payload['avg_response_relevancy']} "
            f"avg_retrieval_ms={run_payload['avg_retrieval_ms']} "
            f"p95_retrieval_ms={run_payload['p95_retrieval_ms']}"
        )
        failures = {
            case_id: checked["missing"]
            for case_id, checked in critical_facts.items()
            if not checked["passed"]
        }
        print(f"Critical facts: {len(critical_facts) - len(failures)}/{len(critical_facts)} cases passed")
        for case_id, missing in failures.items():
            print(f"  FAIL {case_id}: {', '.join(missing)}")
        return run_id
    finally:
        await pg_engine.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        force=True,
    )
    parser = argparse.ArgumentParser(
        description="Run the DIGEMID golden RAGAS evaluation suite and save results to Supabase."
    )
    parser.add_argument("--name", default=None, help="Label for this evaluation run")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--retrieval-mode",
        choices=("vector", "hybrid", "hybrid_rerank"),
        default=None,
        help="Override RETRIEVAL_MODE for ablation runs",
    )
    parser.add_argument(
        "--feedback-only",
        action="store_true",
        help="Evaluate approved regression cases promoted from user feedback (keeps holdout untouched)",
    )
    args = parser.parse_args()
    asyncio.run(
        run_evaluation(
            dataset_path=args.dataset,
            run_name=args.name,
            limit=args.limit,
            retrieval_mode=args.retrieval_mode,
            feedback_only=args.feedback_only,
        )
    )


if __name__ == "__main__":
    main()
