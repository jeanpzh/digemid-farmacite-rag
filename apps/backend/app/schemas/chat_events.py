from typing import Literal, TypeAlias
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, Field, model_serializer, model_validator


class CitationSource(BaseModel):
    document_id: str = Field(serialization_alias="documentId", min_length=1, max_length=200)
    document_version: str = Field(serialization_alias="documentVersion", min_length=1, max_length=200)
    chunk_id: str = Field(serialization_alias="chunkId", min_length=1, max_length=200)
    filename: str = Field(min_length=1, max_length=500)
    url: AnyHttpUrl | None = None


class CitationLocation(BaseModel):
    page: int = Field(ge=1)
    page_label: str | None = Field(default=None, serialization_alias="pageLabel")
    total_pages: int | None = Field(default=None, serialization_alias="totalPages")
    start_index: int = Field(serialization_alias="startIndex", ge=0)
    end_index: int = Field(serialization_alias="endIndex", ge=0)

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


class ComparisonCell(BaseModel):
    status: Literal["cited", "unavailable", "ambiguous", "conflicting"]
    value: str = ""
    qualifier: str | None = None
    citation_label: str | None = None
    source_page: int | None = None
    reason: str | None = None


class ComparisonRow(BaseModel):
    field_key: str
    label: str
    left: ComparisonCell
    right: ComparisonCell


class ComparedProduct(BaseModel):
    query: str
    display_name: str
    active_ingredient: str = ""
    formulation: str = ""
    strength: str = ""
    document_id: str | None = None
    doc_hash: str | None = None
    filename: str | None = None
    source_mode: Literal["medicine_card", "retrieval", "ambiguous", "unresolved"]
    ambiguity_options: list[str] = Field(default_factory=list)


class ComparisonReady(BaseModel):
    """Typed side-by-side medicine comparison table with per-cell page citations (#6)."""

    left: ComparedProduct
    right: ComparedProduct
    rows: list[ComparisonRow] = Field(default_factory=list)
    population_focus: str = "general"
    disclaimer: str | None = None


class TurnMetricsReported(BaseModel):
    """Emitted once at the end of a turn (#12 per-answer cost and latency)."""

    durations_ms: dict[str, float] = Field(default_factory=dict)
    marks_ms: dict[str, float] = Field(default_factory=dict)
    usage: list[ModelUsage] = Field(default_factory=list)
    estimated_cost_usd: float | None = None
    pricing_date: str | None = None
    cache_status: Literal["miss", "exact_hit", "semantic_hit", "bypass"] | None = None
    answer_source: Literal["rag", "cache", "medicine_card", "comparison", "safety_triage"] | None = None
    language: Literal["es", "quz"] | None = None
    reading_level: Literal["standard", "plain"] | None = None
    rewritten_query: str | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        data = handler(self)
        for optional_key in ("cache_status", "answer_source", "language", "reading_level", "rewritten_query"):
            if data.get(optional_key) is None:
                data.pop(optional_key, None)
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
    | ComparisonReady
    | TextDelta
    | TurnMetricsReported
)
