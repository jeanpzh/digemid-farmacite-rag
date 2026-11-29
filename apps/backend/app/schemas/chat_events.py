from typing import Literal, TypeAlias
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, Field, model_serializer, model_validator


class CitationSource(BaseModel):
    document_id: str = Field(min_length=1, max_length=200)
    document_version: str = Field(min_length=1, max_length=200)
    chunk_id: str = Field(min_length=1, max_length=200)
    filename: str = Field(min_length=1, max_length=500)
    url: AnyHttpUrl | None = None


class CitationLocation(BaseModel):
    page: int = Field(ge=1)
    page_label: str | None = None
    total_pages: int | None = None
    start_index: int = Field(ge=0)
    end_index: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_range(self) -> "CitationLocation":
        if self.end_index < self.start_index:
            raise ValueError("citation end_index must be greater than start_index")
        return self


class Citation(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    label: str = Field(pattern=r"^S\d+$", max_length=20)
    source: CitationSource
    location: CitationLocation
    excerpt: str = Field(min_length=1, max_length=1_000)


class RetrievalStatusChanged(BaseModel):
    phase: Literal["retrieval"] = "retrieval"
    state: Literal["active", "complete", "error"]
    label: str


class CitationsAvailable(BaseModel):
    citations: list[Citation]


class TextDelta(BaseModel):
    text: str


class ModelUsage(BaseModel):
    """Provider-reported token or request usage for one model call. None means unknown."""

    stage: Literal["router", "answer", "rerank", "triage"]
    provider: str
    model: str
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    requests: int | None = Field(default=None, ge=0)

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        data = handler(self)
        if data.get("requests") is None:
            data.pop("requests", None)
        return data


class SafetyTriageApplied(BaseModel):
    """Emitted when safety triage escalates or attaches a clinical caution (#10)."""

    level: Literal["caution", "urgent"]
    category: str
    title: str
    message: str
    reason: str
    emergency_contacts: list[dict[str, str]] = Field(default_factory=list)
    decision_ms: float = 0.0


class TurnMetricsReported(BaseModel):
    """Emitted once at the end of a turn (#12 per-answer cost and latency)."""

    durations_ms: dict[str, float] = Field(default_factory=dict)
    marks_ms: dict[str, float] = Field(default_factory=dict)
    usage: list[ModelUsage] = Field(default_factory=list)
    estimated_cost_usd: float | None = None
    pricing_date: str | None = None
    cache_status: Literal["miss", "exact_hit", "semantic_hit", "bypass"] | None = None
    answer_source: Literal["rag", "cache", "medicine_card", "safety_triage"] | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        data = handler(self)
        if data.get("cache_status") is None:
            data.pop("cache_status", None)
        if data.get("answer_source") is None:
            data.pop("answer_source", None)
        return data


class ConversationStarted(BaseModel):
    conversation_id: UUID
    title: str
    assistant_message_id: str
    request_id: str


ChatEvent: TypeAlias = (
    ConversationStarted
    | SafetyTriageApplied
    | RetrievalStatusChanged
    | CitationsAvailable
    | TextDelta
    | TurnMetricsReported
)
