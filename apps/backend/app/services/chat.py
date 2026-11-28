from collections.abc import AsyncIterator, Sequence
import re
from typing import Protocol, runtime_checkable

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
    ):
        self._document_retriever = document_retriever
        self._context_formatter = context_formatter
        self._answer_streamer = answer_streamer
        self._safety_triage = safety_triage

    async def stream(self, messages: Sequence[BaseMessage]) -> AsyncIterator[ChatEvent]:
        question = str(messages[-1].content) if messages else ""
        history = format_history(messages[:-1])
        clock = StageClock()
        clock_token = current_clock.set(clock)

        try:
            if self._safety_triage is not None:
                decision = await self._safety_triage.evaluate(
                    question,
                    history=history,
                )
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
                    yield _build_turn_metrics(clock)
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
                yield _build_turn_metrics(clock)
                return

            yield CitationsAvailable(citations=build_citations(documents))

            context = self._context_formatter.build(documents)
            answer_stream = self._answer_streamer.stream(
                question=question,
                history=history,
                sources=context,
            )
            with clock.stage("generation"):
                async for chunk in stream_with_ttft(answer_stream):
                    if chunk:
                        clock.mark("first_token")
                        yield TextDelta(text=str(chunk))

            yield _build_turn_metrics(clock)
        finally:
            current_clock.reset(clock_token)


def _build_turn_metrics(clock: StageClock) -> TurnMetricsReported:
    usages = clock.usages
    cost = estimate_cost_usd(usages)
    return TurnMetricsReported(
        durations_ms=clock.durations_ms,
        marks_ms=clock.marks_ms,
        usage=usages,
        estimated_cost_usd=cost,
        pricing_date=PRICING_DATE if cost is not None else None,
    )
