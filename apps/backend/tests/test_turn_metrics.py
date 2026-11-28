"""Contract for app.services.turn_metrics (feature #12). These fail until you implement it."""

import time

import pytest

from app.schemas.chat_events import ModelUsage
from app.services.turn_metrics import StageClock, estimate_cost_usd


def test_stage_records_block_duration_in_ms():
    clock = StageClock()
    with clock.stage("retrieval"):
        time.sleep(0.02)

    assert 15 <= clock.durations_ms["retrieval"] < 500


def test_repeated_stage_durations_add_up():
    clock = StageClock()
    for _ in range(2):
        with clock.stage("embedding"):
            time.sleep(0.01)

    assert clock.durations_ms["embedding"] >= 18


def test_stage_is_recorded_even_when_block_raises():
    clock = StageClock()
    with pytest.raises(RuntimeError):
        with clock.stage("router"):
            raise RuntimeError("provider down")

    assert "router" in clock.durations_ms


def test_mark_is_time_since_clock_start_and_keeps_first_value():
    clock = StageClock()
    time.sleep(0.01)
    clock.mark("first_token")
    first = clock.marks_ms["first_token"]
    time.sleep(0.01)
    clock.mark("first_token")

    assert first >= 8
    assert clock.marks_ms["first_token"] == first


PRICES = {("bedrock", "nova-lite"): (0.06, 0.24), ("bedrock", "nova-micro"): (0.035, 0.14)}


def test_cost_sums_input_and_output_tokens_per_million():
    usages = [
        ModelUsage(stage="router", provider="bedrock", model="nova-micro", input_tokens=1_000_000, output_tokens=0),
        ModelUsage(stage="answer", provider="bedrock", model="nova-lite", input_tokens=2_000, output_tokens=500),
    ]

    assert estimate_cost_usd(usages, PRICES) == pytest.approx(0.035 + 0.00012 + 0.00012)


def test_cost_is_unknown_when_any_usage_is_unknown():
    usages = [
        ModelUsage(stage="router", provider="bedrock", model="nova-micro", input_tokens=10, output_tokens=5),
        ModelUsage(stage="answer", provider="bedrock", model="nova-lite", input_tokens=None, output_tokens=None),
    ]

    assert estimate_cost_usd(usages, PRICES) is None


def test_cost_is_unknown_for_unpriced_model():
    usages = [ModelUsage(stage="answer", provider="groq", model="qwen", input_tokens=10, output_tokens=5)]

    assert estimate_cost_usd(usages, PRICES) is None


def test_no_calls_cost_zero():
    assert estimate_cost_usd([], PRICES) == 0.0


def test_router_and_response_generator_capture_real_usage_and_stages():
    import asyncio
    from langchain_core.documents import Document
    from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage

    from app.schemas.chat_events import TextDelta, TurnMetricsReported
    from app.services.chat import ChatService
    from app.services.context_builder import ContextBuilder
    from app.services.query_router import QueryRoute, QueryRouter
    from app.services.response_generator import ResponseGenerator

    class FakeBedrockRouterModel:
        model_id = "us.amazon.nova-micro-v1:0"

        def with_structured_output(self, schema, **kwargs):
            assert kwargs.get("include_raw") is True

            class Runner:
                async def ainvoke(self, prompt_value):
                    return {
                        "raw": AIMessage(
                            content="",
                            usage_metadata={
                                "input_tokens": 100,
                                "output_tokens": 20,
                                "total_tokens": 120,
                            },
                        ),
                        "parsed": QueryRoute(
                            search_query="dosis máxima paracetamol",
                            medicines=["paracetamol"],
                            intent="maximum_dose",
                        ),
                        "parsing_error": None,
                    }

            return Runner()

    class FakeBedrockAnswerModel:
        model_id = "us.amazon.nova-lite-v1:0"

        async def astream(self, prompt_value):
            yield AIMessageChunk(content="La dosis máxima ")
            yield AIMessageChunk(content="es 4 g [S1].")
            # Bedrock sends usage_metadata on the trailing metadata-only chunk.
            yield AIMessageChunk(
                content="",
                usage_metadata={
                    "input_tokens": 500,
                    "output_tokens": 30,
                    "total_tokens": 530,
                },
            )

    router = QueryRouter(model=FakeBedrockRouterModel())

    class FakeRetriever:
        async def ainvoke(self, query, *, history=""):
            await router.route(query, history=history)
            return [
                Document(
                    id="chunk-1",
                    page_content="Dosis máxima 4 g al día.",
                    metadata={"filename": "PARACETAMOL.pdf", "page": 0},
                )
            ]

    service = ChatService(
        document_retriever=FakeRetriever(),
        context_formatter=ContextBuilder(),
        answer_streamer=ResponseGenerator(model=FakeBedrockAnswerModel()),
    )

    async def run():
        return [ev async for ev in service.stream([HumanMessage(content="¿Dosis máxima?")])]

    events = asyncio.run(run())
    deltas = [ev.text for ev in events if isinstance(ev, TextDelta)]
    metrics = [ev for ev in events if isinstance(ev, TurnMetricsReported)]

    assert "".join(deltas) == "La dosis máxima es 4 g [S1]."
    assert len(metrics) == 1
    report = metrics[0]
    assert set(report.durations_ms) >= {"retrieval", "router", "generation"}
    assert "first_token" in report.marks_ms
    assert [(u.stage, u.provider, u.model, u.input_tokens, u.output_tokens) for u in report.usage] == [
        ("router", "bedrock", "us.amazon.nova-micro-v1:0", 100, 20),
        ("answer", "bedrock", "us.amazon.nova-lite-v1:0", 500, 30),
    ]
    expected_cost = (100 * 0.035 + 20 * 0.14 + 500 * 0.06 + 30 * 0.24) / 1_000_000
    assert report.estimated_cost_usd == pytest.approx(expected_cost)
    assert report.pricing_date is not None
