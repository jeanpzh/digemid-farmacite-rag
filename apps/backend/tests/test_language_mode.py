"""Unit tests for Southern Quechua detection, token preservation, and plain-language chat mode (#8)."""

from __future__ import annotations

import asyncio

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage

from app.configs.prompts import (
    ANSWER_PROMPT,
    PLAIN_SPANISH_ANSWER_PROMPT,
    QUECHUA_ANSWER_PROMPT,
)
from app.schemas.chat_events import SafetyTriageApplied, TextDelta, TurnMetricsReported
from app.services.chat import ChatService
from app.services.language_mode import (
    LanguageModeService,
    QueryRewriteResult,
    detect_quechua_signal,
    select_answer_prompt,
    verify_rewrite_preserves_tokens,
)
from app.services.safety_triage import SafetyTriageService


def test_detect_quechua_signal_recognizes_quechua_and_mixed_input_without_false_positives():
    assert detect_quechua_signal("Paracetamol 500 mg tabletata, ¿hayk'ata huk p'unchawpi upyayman?") is True
    assert detect_quechua_signal("Wiksayuq warmi ibuprofeno 200 mg upyayta atinmanchu?") is True
    assert detect_quechua_signal("Wawaypaq ibuprofeno jarabe hayk'a?") is True
    # Pure Spanish medical questions must not trigger Quechua auto-detection.
    assert detect_quechua_signal("¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta?") is False
    assert detect_quechua_signal("¿Cuáles son las contraindicaciones de diclofenaco sódico gel?") is False


def test_verify_rewrite_preserves_tokens_restores_dropped_dosages():
    orig = "Paracetamol 500 mg tabletata huk p'unchawpi hayk'a upyayman?"
    # Suppose rewriter dropped "500 mg"
    repaired = verify_rewrite_preserves_tokens(orig, "¿Cuál es la dosis máxima diaria de paracetamol tableta?")
    assert "500 mg" in repaired

    # When preserved already, leaves string unchanged.
    ok = "¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta?"
    assert verify_rewrite_preserves_tokens(orig, ok) == ok


def test_select_answer_prompt_routes_each_mode():
    assert select_answer_prompt("es", "standard") is ANSWER_PROMPT
    assert select_answer_prompt("es", "plain") is PLAIN_SPANISH_ANSWER_PROMPT
    assert select_answer_prompt("quz", "standard") is QUECHUA_ANSWER_PROMPT
    assert select_answer_prompt("quz", "plain") is QUECHUA_ANSWER_PROMPT


def test_chat_service_rewrites_quechua_before_safety_triage_and_retrieval():
    retrieved_queries: list[str] = []
    used_prompts: list[object] = []

    class FakeLanguageMode:
        async def rewrite_to_spanish(self, question: str, *, history: str = "", force: bool = False):
            if "chunka" in question.lower():
                return QueryRewriteResult(
                    original_question=question,
                    spanish_query="Tomé 15 tabletas de paracetamol 500 mg hace 1 hora y tengo dolor de estómago",
                    was_rewritten=True,
                    detected_quechua=True,
                )
            return QueryRewriteResult(
                original_question=question,
                spanish_query="¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta en adultos?",
                was_rewritten=True,
                detected_quechua=True,
            )

    class FakeRetriever:
        async def ainvoke(self, query: str, *, history: str = "") -> list[Document]:
            retrieved_queries.append(query)
            return [
                Document(
                    page_content="No se excederá de 3g de paracetamol en 24 horas.",
                    metadata={
                        "document_id": "19",
                        "doc_hash": "hash-para-500",
                        "chunk_id": "c-1",
                        "filename": "PARACETAMOL500_Tableta.pdf",
                        "page": 0,
                        "page_label": "1",
                        "start_index": 0,
                    },
                )
            ]

    class FakeFormatter:
        def build(self, documents: list[Document]) -> str:
            return "[S1] No se excederá de 3g de paracetamol en 24 horas."

    class FakeStreamer:
        async def stream(self, *, question: str, history: str, sources: str, prompt=ANSWER_PROMPT):
            used_prompts.append(prompt)
            yield "Paracetamol 500 mg: ama 3 g/p'unchawmanta aswanta upyaychu [S1]."

    chat = ChatService(
        document_retriever=FakeRetriever(),
        context_formatter=FakeFormatter(),
        answer_streamer=FakeStreamer(),
        safety_triage=SafetyTriageService(classifier_model=None),
        language_mode=FakeLanguageMode(),
    )

    async def _run(text: str, *, language="es", reading_level="standard"):
        return [
            ev
            async for ev in chat.stream(
                [HumanMessage(content=text)],
                language=language,
                reading_level=reading_level,
            )
        ]

    # 1. Quechua question rewrites to Spanish for retrieval and uses QUECHUA_ANSWER_PROMPT.
    events = asyncio.run(
        _run("Paracetamol 500 mg tabletata, ¿hayk'ata huk p'unchawpi upyayman?", language="quz")
    )
    assert retrieved_queries == ["¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta en adultos?"]
    assert used_prompts[-1] is QUECHUA_ANSWER_PROMPT
    metrics = [e for e in events if isinstance(e, TurnMetricsReported)][-1]
    assert metrics.language == "quz"
    assert metrics.rewritten_query == "¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta en adultos?"

    # 2. Quechua overdose emergency still triggers SAMU 106 escalation via rewritten Spanish!
    urgent_events = asyncio.run(
        _run("Chunka pichqayuq paracetamol tabletata upyaruni, wiksáy nanawan", language="quz")
    )
    assert any(isinstance(e, SafetyTriageApplied) and e.level == "urgent" for e in urgent_events)

    # 3. Plain Spanish mode uses PLAIN_SPANISH_ANSWER_PROMPT.
    plain_events = asyncio.run(
        _run("¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta?", language="es", reading_level="plain")
    )
    assert used_prompts[-1] is PLAIN_SPANISH_ANSWER_PROMPT
    plain_metrics = [e for e in plain_events if isinstance(e, TurnMetricsReported)][-1]
    assert plain_metrics.reading_level == "plain"


def test_failed_rewrite_gives_emergency_numbers_instead_of_an_unchecked_answer():
    class DownModel:
        def with_structured_output(self, *args, **kwargs):
            return self

        async def ainvoke(self, prompt):
            raise RuntimeError("model unavailable")

    class FailingRetriever:
        async def ainvoke(self, query, *, history=""):
            raise AssertionError("RAG must not answer a question that safety triage could not read")

    chat = ChatService(
        document_retriever=FailingRetriever(),
        context_formatter=None,
        answer_streamer=None,
        safety_triage=SafetyTriageService(classifier_model=None),
        language_mode=LanguageModeService(DownModel()),
    )

    async def _run(text: str):
        return [ev async for ev in chat.stream([HumanMessage(content=text)], language="quz")]

    events = asyncio.run(_run("Chunka pichqayuq paracetamol tabletata upyaruni, wiksáy nanawan"))
    answer = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert "106" in answer and "116" in answer
    assert isinstance(events[-1], TurnMetricsReported)

    # Triage still reads what was written in Spanish.
    urgent = asyncio.run(_run("Me tomé 20 pastillas de paracetamol"))
    assert any(isinstance(e, SafetyTriageApplied) and e.level == "urgent" for e in urgent)
