from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


MessageRole = Literal["user", "assistant"]


class TextPartInput(BaseModel):
    type: Literal["text"]
    text: str = Field(max_length=20_000)


class ConversationMessageInput(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    role: MessageRole
    parts: list[TextPartInput] = Field(min_length=1, max_length=32)

    @property
    def text(self) -> str:
        return "".join(
            part.text for part in self.parts
        ).strip()


class ChatRequest(BaseModel):
    conversation_id: UUID | None = Field(default=None, alias="conversationId")
    request_id: str = Field(alias="requestId", min_length=1, max_length=200)
    messages: list[ConversationMessageInput] = Field(min_length=1, max_length=7)
    language: Literal["es", "quz"] = Field(default="es")
    reading_level: Literal["standard", "plain"] = Field(default="standard", alias="readingLevel")

    model_config = ConfigDict(populate_by_name=True)

    @property
    def message(self) -> ConversationMessageInput:
        return self.messages[-1]

    @field_validator("messages")
    @classmethod
    def validate_last_message(cls, messages: list[ConversationMessageInput]) -> list[ConversationMessageInput]:
        if messages[-1].role != "user" or not messages[-1].text:
            raise ValueError("the last message must be a non-empty user message")
        if sum(len(part.text) for part in messages[-1].parts) > 20_000:
            raise ValueError("the user message is too long")
        return messages
