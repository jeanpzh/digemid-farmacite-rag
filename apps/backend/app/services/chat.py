from collections.abc import AsyncIterator, Sequence
import re
from typing import Any, Literal, Protocol, runtime_checkable

from langchain_core.documents import Document
from langchain_core.messages import BaseMessage

from app.schemas.chat_events import (
    ChatEvent,
    CitationsAvailable,
    RetrievalStatusChanged,
    SafetyTriageApplied,
    TextDelta,
    TurnMetricsReported,
)
from app.services.citations import build_citations
from app.services.observability import stream_with_ttft
from app.services.safety_triage import SafetyTriageService
from app.services.turn_metrics import (
    PRICING_DATE,
    StageClock,
    current_clock,
    estimate_cost_usd,
)

MAX_HISTORY_MESSAGES = 6


@runtime_checkable
class DocumentRetriever(Protocol):
    async def ainvoke(self, query: str, *, history: str = "") -> list[Document]: ...


@runtime_checkable
class ContextFormatter(Protocol):
    def build(self, documents: list[Document]) -> str: ...


@runtime_checkable
class AnswerStreamer(Protocol):
    def stream(
        self,
        *,
        question: str,
        history: str,
        sources: str,
    ) -> AsyncIterator[str]: ...


def format_history(messages: Sequence[BaseMessage]) -> str:
    history = []
    for message in messages[-MAX_HISTORY_MESSAGES:]:
        content = str(message.content).strip()
        if not content:
            continue
        if message.type == "ai":
            content = re.sub(r"\[S\d+\]", "", content).strip()
            if not content:
                continue
        role = {
            "human": "Usuario",
            "ai": "Asistente",
            "system": "Sistema",
        }.get(message.type, "Asistente")
        history.append(f"{role}: {content}")
    return "\n".join(history)

class ChatService:
    def __init__(
        self,
        document_retriever: DocumentRetriever,
        context_formatter: ContextFormatter,
        answer_streamer: AnswerStreamer,
        safety_triage: SafetyTriageService | None = None,
        answer_cache: Any | None = None,
        medicine_card_store: Any | None = None,
        medicine_comparison: Any | None = None,
    ):
        self._document_retriever = document_retriever
        self._context_formatter = context_formatter
        self._answer_streamer = answer_streamer
        self._safety_triage = safety_triage
        self._answer_cache = answer_cache
        self._medicine_card_store = medicine_card_store
        self._medicine_comparison = medicine_comparison

    async def stream(self, messages: Sequence[BaseMessage]) -> AsyncIterator[ChatEvent]:
        question = str(messages[-1].content) if messages else ""
        history = format_history(messages[:-1])
        clock = StageClock()
        clock_token = current_clock.set(clock)
        safety_level = "normal"
        cache_status: Literal["miss", "exact_hit", "semantic_hit", "bypass"] | None = None
        cache_revision: int | None = None
        cache_embedding: list[float] | None = None

        try:
            if self._safety_triage is not None:
                decision = await self._safety_triage.evaluate(
                    question,
                    history=history,
                )
                safety_level = decision.level
                if decision.level in ("urgent", "caution"):
                    yield SafetyTriageApplied(
                        level=decision.level,
                        category=decision.category,
                        title=decision.title or "",
                        message=decision.message or "",
                        reason=decision.reason,
                        emergency_contacts=list(decision.emergency_contacts),
                        decision_ms=decision.decision_ms,
                    )
                if decision.level == "urgent" and decision.response_text:
                    clock.mark("first_token")
                    yield TextDelta(text=decision.response_text)
                    yield _build_turn_metrics(clock, cache_status="bypass" if self._answer_cache is not None else None)
                    return

            if self._medicine_card_store is not None:
                with clock.stage("medicine_card"):
                    card_result = self._medicine_card_store.lookup_for_chat(
                        question,
                        history=history,
                        safety_level=safety_level,
                    )
                if card_result.status == "hit" and card_result.answer_text and card_result.citations:
                    yield RetrievalStatusChanged(
                        phase="retrieval",
                        state="complete",
                        label=f"Ficha estructurada verificada · {card_result.display_name}",
                    )
                    yield CitationsAvailable(citations=card_result.citations)
                    clock.mark("first_token")
                    yield TextDelta(text=card_result.answer_text)
                    yield _build_turn_metrics(
                        clock,
                        cache_status="bypass" if self._answer_cache is not None else None,
                        answer_source="medicine_card",
                    )
                    return
                if card_result.status == "ambiguous" and card_result.answer_text:
                    yield RetrievalStatusChanged(
                        phase="retrieval",
                        state="complete",
                        label="Múltiples presentaciones encontradas",
                    )
                    clock.mark("first_token")
                    yield TextDelta(text=card_result.answer_text)
                    yield _build_turn_metrics(
                        clock,
                        cache_status="bypass" if self._answer_cache is not None else None,
                        answer_source="medicine_card",
                    )
                    return

            if self._medicine_comparison is not None:
                with clock.stage("comparison"):
                    comparison_result = await self._medicine_comparison.compare_from_question(
                        question,
                        history=history,
                        safety_level=safety_level,
                    )
                if comparison_result is not None:
                    comp = comparison_result.comparison
                    yield RetrievalStatusChanged(
                        phase="retrieval",
                        state="complete",
                        label=f"Comparación verificada · {comp.left.display_name} vs {comp.right.display_name}",
                    )
                    if comparison_result.citations:
                        yield CitationsAvailable(citations=comparison_result.citations)
                    yield comp
                    clock.mark("first_token")
                    yield TextDelta(text=comparison_result.summary_markdown)
                    yield _build_turn_metrics(
                        clock,
                        cache_status="bypass" if self._answer_cache is not None else None,
                        answer_source="comparison",
                    )
                    return

            if self._answer_cache is not None:
                lookup_result, cache_embedding = await self._answer_cache.lookup(
                    question,
                    history=history,
                    safety_level=safety_level,
                )
                cache_status = lookup_result.status
                cache_revision = lookup_result.collection_revision
                if (
                    lookup_result.status in ("exact_hit", "semantic_hit")
                    and lookup_result.answer_text
                    and lookup_result.citations is not None
                ):
                    yield RetrievalStatusChanged(
                        phase="retrieval",
                        state="complete",
                        label="Respuesta recuperada desde caché verificada",
                    )
                    yield CitationsAvailable(citations=lookup_result.citations)
                    clock.mark("first_token")
                    yield TextDelta(text=lookup_result.answer_text)
                    yield _build_turn_metrics(clock, cache_status=cache_status)
                    return

            yield RetrievalStatusChanged(
                phase="retrieval",
                state="active",
                label="Buscando fuentes relevantes",
            )

            try:
                with clock.stage("retrieval"):
                    documents = await self._document_retriever.ainvoke(
                        question,
                        history=history,
                    )
            except Exception:
                yield RetrievalStatusChanged(
                    phase="retrieval",
                    state="error",
                    label="No se pudieron recuperar fuentes",
                )
                raise

            yield RetrievalStatusChanged(
                phase="retrieval",
                state="complete",
                label=(
                    f"Se encontraron {len(documents)} fuentes"
                    if documents
                    else "Sin evidencia suficiente"
                ),
            )

            if not documents:
                clock.mark("first_token")
                yield TextDelta(
                    text="No encontré evidencia suficiente en las fuentes oficiales para responder esta consulta."
                )
                yield _build_turn_metrics(clock, cache_status=cache_status)
                return

            citations = build_citations(documents)
            yield CitationsAvailable(citations=citations)

            context = self._context_formatter.build(documents)
            answer_stream = self._answer_streamer.stream(
                question=question,
                history=history,
                sources=context,
            )
            generated_parts: list[str] = []
            with clock.stage("generation"):
                async for chunk in stream_with_ttft(answer_stream):
                    if chunk:
                        clock.mark("first_token")
                        text_chunk = str(chunk)
                        generated_parts.append(text_chunk)
                        yield TextDelta(text=text_chunk)

            if (
                self._answer_cache is not None
                and cache_status == "miss"
                and cache_revision is not None
                and generated_parts
            ):
                await self._answer_cache.store(
                    question=question,
                    answer_text="".join(generated_parts),
                    citations=citations,
                    expected_revision=cache_revision,
                    query_embedding=cache_embedding,
                )

            yield _build_turn_metrics(clock, cache_status=cache_status)
        finally:
            current_clock.reset(clock_token)


def _build_turn_metrics(
    clock: StageClock,
    *,
    cache_status: Literal["miss", "exact_hit", "semantic_hit", "bypass"] | None = None,
    answer_source: Literal["rag", "cache", "medicine_card", "comparison", "safety_triage"] | None = None,
) -> TurnMetricsReported:
    usages = clock.usages
    cost = estimate_cost_usd(usages)
    return TurnMetricsReported(
        durations_ms=clock.durations_ms,
        marks_ms=clock.marks_ms,
        usage=usages,
        estimated_cost_usd=cost,
        pricing_date=PRICING_DATE if cost is not None else None,
        cache_status=cache_status,
        answer_source=answer_source,
    )
