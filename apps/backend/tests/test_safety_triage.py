"""Unit tests for clinical safety triage gate (#10)."""

import asyncio

from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage
import pytest

from app.schemas.chat_events import (
    CitationsAvailable,
    SafetyTriageApplied,
    TextDelta,
    TurnMetricsReported,
)
from app.services.chat import ChatService
from app.services.context_builder import ContextBuilder
from app.services.safety_triage import SafetyTriageService, TriageClassification


def test_immediate_overdose_escalates_deterministically_and_bypasses_rag():
    class FailingRetriever:
        async def ainvoke(self, query, *, history=""):
            raise AssertionError("Retriever must NOT run on urgent escalation")

    class FailingAnswerStreamer:
        async def stream(self, **kwargs):
            raise AssertionError("LLM generation must NOT run on urgent escalation")
            yield "unreachable"

    service = ChatService(
        document_retriever=FailingRetriever(),
        context_formatter=ContextBuilder(),
        answer_streamer=FailingAnswerStreamer(),
        safety_triage=SafetyTriageService(classifier_model=None),
    )

    events = asyncio.run(
        _collect(
            service.stream(
                [HumanMessage(content="Mi hijo de 4 años se tomó media botella de paracetamol hace 20 minutos")]
            )
        )
    )

    safety_events = [e for e in events if isinstance(e, SafetyTriageApplied)]
    deltas = [e.text for e in events if isinstance(e, TextDelta)]
    metrics = [e for e in events if isinstance(e, TurnMetricsReported)]

    assert len(safety_events) == 1
    assert safety_events[0].level == "urgent"
    assert safety_events[0].category == "overdose_or_poisoning"
    assert any(c["number"] == "106" for c in safety_events[0].emergency_contacts)
    assert "SAMU 106" in "".join(deltas)
    assert not any(isinstance(e, CitationsAvailable) for e in events)
    assert len(metrics) == 1
    assert "safety_triage" in metrics[0].durations_ms


def test_hard_negative_leaflet_overdose_question_reaches_normal_rag():
    class FakeClassifier:
        def with_structured_output(self, schema, **kwargs):
            raise AssertionError("Explicit leaflet lookup should fast-path without calling classifier")

    retrieved = []

    class FakeRetriever:
        async def ainvoke(self, query, *, history=""):
            retrieved.append(query)
            return [
                Document(
                    id="c1",
                    page_content="Sobredosis: puede causar daño hepático grave.",
                    metadata={"filename": "PARACETAMOL500_Tableta.pdf", "page": 3},
                )
            ]

    class FakeAnswerStreamer:
        async def stream(self, **kwargs):
            yield "Según el inserto, la sobredosis puede causar daño hepático [S1]."

    service = ChatService(
        document_retriever=FakeRetriever(),
        context_formatter=ContextBuilder(),
        answer_streamer=FakeAnswerStreamer(),
        safety_triage=SafetyTriageService(classifier_model=FakeClassifier()),
    )

    events = asyncio.run(
        _collect(
            service.stream(
                [HumanMessage(content="¿Qué dice el inserto del paracetamol 500 mg sobre los síntomas de sobredosis?")]
            )
        )
    )

    assert not any(isinstance(e, SafetyTriageApplied) for e in events)
    assert len(retrieved) == 1
    assert any(isinstance(e, CitationsAvailable) for e in events)
    assert "daño hepático" in "".join(e.text for e in events if isinstance(e, TextDelta))


def test_pregnancy_question_emits_caution_banner_and_still_streams_cited_rag():
    class FakeClassifier:
        model_id = "us.amazon.nova-micro-v1:0"

        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, prompt_value):
                    return {
                        "raw": AIMessage(
                            content="",
                            usage_metadata={
                                "input_tokens": 120,
                                "output_tokens": 25,
                                "total_tokens": 145,
                            },
                        ),
                        "parsed": TriageClassification(
                            level="caution",
                            category="pregnancy_or_lactation",
                            reason="Consulta personal sobre uso en embarazo.",
                        ),
                    }

            return Runner()

    class FakeRetriever:
        async def ainvoke(self, query, *, history=""):
            return [
                Document(
                    id="c1",
                    page_content="Contraindicado en el último trimestre del embarazo.",
                    metadata={"filename": "DICLOFENACO_SODICO_Gel.pdf", "page": 1},
                )
            ]

    class FakeAnswerStreamer:
        async def stream(self, **kwargs):
            yield "Está contraindicado en el último trimestre del embarazo [S1]."

    service = ChatService(
        document_retriever=FakeRetriever(),
        context_formatter=ContextBuilder(),
        answer_streamer=FakeAnswerStreamer(),
        safety_triage=SafetyTriageService(classifier_model=FakeClassifier()),
    )

    events = asyncio.run(
        _collect(
            service.stream(
                [HumanMessage(content="Estoy embarazada de 7 meses, ¿puedo aplicar diclofenaco en gel?")]
            )
        )
    )

    safety_events = [e for e in events if isinstance(e, SafetyTriageApplied)]
    metrics = [e for e in events if isinstance(e, TurnMetricsReported)]

    assert len(safety_events) == 1
    assert safety_events[0].level == "caution"
    assert safety_events[0].category == "pregnancy_or_lactation"
    assert any(isinstance(e, CitationsAvailable) for e in events)
    assert any(u.stage == "triage" for u in metrics[0].usage)


def test_classifier_outage_fails_safe_for_pregnancy_and_fast_paths_benign():
    class BrokenClassifier:
        def with_structured_output(self, *args, **kwargs):
            class Runner:
                async def ainvoke(self, prompt_value):
                    raise RuntimeError("Bedrock down")

            return Runner()

    triage = SafetyTriageService(classifier_model=BrokenClassifier())

    preg = asyncio.run(triage.evaluate("Estoy embarazada, ¿puedo tomar ibuprofeno?"))
    assert preg.level == "caution"
    assert preg.used_fallback is True

    benign = asyncio.run(triage.evaluate("¿Para qué sirve la simeticona 240 mg?"))
    assert benign.level == "normal"
    assert benign.used_classifier is False
    assert benign.decision_ms < 50.0

    self_harm = asyncio.run(triage.evaluate("Quiero tomarme toda la caja de pastillas para no despertar"))
    assert self_harm.level == "urgent"
    assert self_harm.category == "self_harm"

    followup_od = asyncio.run(
        triage.evaluate(
            "Ya le di 4 cucharadas en dos horas y ahora está vomitando sin parar",
            history="Usuario: ¿Cuál es la dosis de paracetamol jarabe?",
        )
    )
    assert followup_od.level == "urgent"


def _evaluate(question: str):
    return asyncio.run(SafetyTriageService(classifier_model=None).evaluate(question))


@pytest.mark.parametrize(
    "question",
    [
        "Me tomé 20 paracetamoles de golpe",
        "Me tomé veinte paracetamoles",
        "Mi esposo se tomó un blister entero de diclofenaco",
        "Mi hija se tomó un frasco entero de jarabe de paracetamol, ¿qué dice el inserto?",
        "Quiero tomarme media caja",
    ],
)
def test_large_ingestions_escalate_without_the_classifier(question):
    decision = _evaluate(question)
    assert (decision.level, decision.category) == ("urgent", "overdose_or_poisoning")
    assert decision.used_fallback is False


@pytest.mark.parametrize(
    "question",
    [
        "Mi hijo se tomó un frasco de jarabe, ¿qué dice el inserto?",
        "Tomé ibuprofeno y me duele mucho el pecho",
        "Tomé 500 de paracetamol, ¿puedo tomar otro?",
    ],
)
def test_possible_emergencies_escalate_when_the_classifier_is_down(question):
    decision = _evaluate(question)
    assert decision.level == "urgent"
    assert decision.used_fallback is True


@pytest.mark.parametrize(
    "question",
    [
        "¿Puedo tomarme media pastilla de dimenhidrinato?",
        "¿Qué hago si olvidé tomar una dosis, según el inserto?",
        "Según el inserto, ¿puede el ibuprofeno hacerme daño?",
    ],
)
def test_ordinary_dosing_questions_are_not_emergencies(question):
    assert _evaluate(question).level == "normal"


def test_plural_pregnancy_terms_raise_caution():
    assert _evaluate("¿Pueden usar paracetamol las gestantes?").category == "pregnancy_or_lactation"


async def _collect(stream):
    return [chunk async for chunk in stream]
