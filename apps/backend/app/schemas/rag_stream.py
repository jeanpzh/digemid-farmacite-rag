"""Vercel AI SDK UI message stream wire models and SSE encoding."""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.chat_events import Citation, RetrievalStatusChanged

STREAM_MEDIA_TYPE = "text/event-stream"
STREAM_HEADERS = {
    "content-type": STREAM_MEDIA_TYPE,
    "cache-control": "no-cache, no-transform",
    "connection": "keep-alive",
    "content-encoding": "none",
    "x-accel-buffering": "no",
    "x-vercel-ai-ui-message-stream": "v1",
}


class StartEvent(BaseModel):
    type: Literal["start"] = "start"
    message_id: str = Field(alias="messageId")
    message_metadata: dict[str, str] | None = Field(
        default=None,
        alias="messageMetadata",
    )

    model_config = ConfigDict(populate_by_name=True)


class RetrievalStatusEvent(BaseModel):
    type: Literal["data-status"] = "data-status"
    data: RetrievalStatusChanged
    transient: bool = True


class CitationEvent(BaseModel):
    type: Literal["data-citation"] = "data-citation"
    id: str
    data: Citation


class TurnMetricsEvent(BaseModel):
    type: Literal["data-metrics"] = "data-metrics"
    data: dict


class SafetyTriageEvent(BaseModel):
    type: Literal["data-safety"] = "data-safety"
    data: dict


class ComparisonEvent(BaseModel):
    type: Literal["data-comparison"] = "data-comparison"
    data: dict


class TextStartEvent(BaseModel):
    type: Literal["text-start"] = "text-start"
    id: str


class TextDeltaEvent(BaseModel):
    type: Literal["text-delta"] = "text-delta"
    id: str
    delta: str


class TextEndEvent(BaseModel):
    type: Literal["text-end"] = "text-end"
    id: str


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    error_text: str = Field(alias="errorText")

    model_config = ConfigDict(populate_by_name=True)


class FinishEvent(BaseModel):
    type: Literal["finish"] = "finish"
    finish_reason: Literal[
        "stop", "length", "content-filter", "tool-calls", "error", "other"
    ] = Field(default="stop", alias="finishReason")

    model_config = ConfigDict(populate_by_name=True)


StreamEvent = (
    StartEvent
    | RetrievalStatusEvent
    | SafetyTriageEvent
    | CitationEvent
    | ComparisonEvent
    | TurnMetricsEvent
    | TextStartEvent
    | TextDeltaEvent
    | TextEndEvent
    | ErrorEvent
    | FinishEvent
)


def encode_event(event: StreamEvent) -> str:
    payload = json.dumps(
        event.model_dump(mode="json", by_alias=True),
        ensure_ascii=False,
    )
    return f"data: {payload}\n\n"
