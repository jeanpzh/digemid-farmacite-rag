import asyncio
import json

from app.adapters.vercel_ai_stream import VercelAIStream
from app.schemas.chat_events import (
    CitationsAvailable,
    Citation,
    CitationLocation,
    CitationSource,
    RetrievalStatusChanged,
    TextDelta,
)


async def _events():
    yield RetrievalStatusChanged(
        state="complete",
        label="Se encontraron 1 fuentes",
    )
    yield CitationsAvailable(
        citations=[
            Citation(
                id="cit_1",
                label="S1",
                source=CitationSource(
                    document_id="document-1",
                    document_version="version-1",
                    chunk_id="chunk-1",
                    filename="fuente.pdf",
                ),
                location=CitationLocation(
                    page=3,
                    start_index=10,
                    end_index=29,
                ),
                excerpt="Fuente verificable.",
            )
        ]
    )
    yield TextDelta(text="respuesta")


def test_vercel_ai_stream_maps_application_events_to_ui_stream():
    chunks = asyncio.run(_collect(VercelAIStream(_events()).stream()))

    assert _payload(chunks[0])["type"] == "start"
    assert _payload(chunks[1]) == {
        "type": "data-status",
        "data": {
            "phase": "retrieval",
            "state": "complete",
            "label": "Se encontraron 1 fuentes",
        },
        "transient": True,
    }
    assert _payload(chunks[2])["type"] == "data-citation"
    assert _payload(chunks[2])["id"] == "cit_1"
    assert _payload(chunks[2])["data"]["label"] == "S1"
    assert _payload(chunks[2])["data"]["source"]["documentId"] == "document-1"
    assert _payload(chunks[2])["data"]["source"]["chunkId"] == "chunk-1"
    assert _payload(chunks[3])["type"] == "text-start"
    assert _payload(chunks[4])["type"] == "text-delta"
    assert _payload(chunks[5])["type"] == "text-end"
    assert _payload(chunks[6]) == {"type": "finish", "finishReason": "stop"}
    assert chunks[7] == "data: [DONE]\n\n"


def test_vercel_ai_stream_does_not_open_text_part_before_text():
    async def events():
        yield RetrievalStatusChanged(state="active", label="Buscando fuentes")

    chunks = asyncio.run(_collect(VercelAIStream(events()).stream()))
    types = [_payload(chunk)["type"] for chunk in chunks[:-1]]

    assert types == ["start", "data-status", "finish"]
    assert chunks[-1] == "data: [DONE]\n\n"


def test_vercel_ai_stream_finishes_with_error_after_source_failure():
    async def events():
        yield RetrievalStatusChanged(state="active", label="Buscando fuentes")
        raise RuntimeError("retrieval failed")

    chunks = asyncio.run(_collect(VercelAIStream(events()).stream()))

    assert _payload(chunks[-2]) == {
        "type": "finish",
        "finishReason": "error",
    }
    assert chunks[-1] == "data: [DONE]\n\n"


def _payload(chunk: str) -> dict:
    return json.loads(chunk.removeprefix("data: ").strip())


async def _collect(stream):
    return [chunk async for chunk in stream]


def test_vercel_ai_stream_encodes_turn_metrics_as_data_part():
    from app.schemas.chat_events import ModelUsage, TurnMetricsReported

    async def events():
        yield TextDelta(text="respuesta")
        yield TurnMetricsReported(
            durations_ms={"retrieval": 812.5},
            marks_ms={"first_token": 1020.0},
            usage=[ModelUsage(stage="answer", provider="bedrock", model="m", input_tokens=10, output_tokens=None)],
            estimated_cost_usd=None,
        )

    chunks = asyncio.run(_collect(VercelAIStream(events()).stream()))
    metrics = [_payload(c) for c in chunks if '"data-metrics"' in c]

    assert metrics == [
        {
            "type": "data-metrics",
            "data": {
                "durations_ms": {"retrieval": 812.5},
                "marks_ms": {"first_token": 1020.0},
                "usage": [
                    {"stage": "answer", "provider": "bedrock", "model": "m", "input_tokens": 10, "output_tokens": None}
                ],
                "estimated_cost_usd": None,
                "pricing_date": None,
            },
        }
    ]
