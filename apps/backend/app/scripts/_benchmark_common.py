"""Shared setup and event collection for live chat benchmarks."""

from functools import partial
import time
from typing import Any

from langchain_core.messages import BaseMessage
from sqlalchemy.engine import Engine

from app.db import vector_engine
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
from app.services.chat import ChatService
from app.services.language_mode import ReadingLevel, ResponseLanguage


def benchmark_chat_factory(db_engine: Engine) -> partial[ChatService]:
    """Share models and a vector store across uncached benchmark variants."""
    return partial(
        create_chat_service,
        model=create_model(),
        router_model=create_router_model(),
        vector_store=create_vector_store(create_embedding_service(), vector_engine()),
        metadata_engine=db_engine,
        retrieval_mode="hybrid_rerank",
        use_cache=False,
    )


async def run_turn(
    chat_service: ChatService,
    messages: list[BaseMessage],
    *,
    language: ResponseLanguage = "es",
    reading_level: ReadingLevel = "standard",
) -> dict[str, Any]:
    t0 = time.perf_counter()
    first_row_ms: float | None = None
    parts: list[str] = []
    citations: list[dict[str, Any]] = []
    comparison: ComparisonReady | None = None
    metrics = TurnMetricsReported()

    async for event in chat_service.stream(messages, language=language, reading_level=reading_level):
        if first_row_ms is None and isinstance(event, (ComparisonReady, TextDelta)):
            first_row_ms = round((time.perf_counter() - t0) * 1000.0, 1)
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
        elif isinstance(event, TextDelta):
            parts.append(event.text)
        elif isinstance(event, TurnMetricsReported):
            metrics = event

    total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "answer": "".join(parts).strip(),
        "citations": citations,
        "comparison": comparison,
        "first_row_ms": first_row_ms or total_ms,
        "total_ms": total_ms,
        "cost_usd": metrics.estimated_cost_usd or 0.0,
        "answer_source": metrics.answer_source or "rag",
        "rewritten_query": metrics.rewritten_query,
    }
