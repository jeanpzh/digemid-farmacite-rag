from typing import Any

from langchain_core.prompts import PromptTemplate

from app.configs.prompts import ANSWER_PROMPT
from app.schemas.chat_events import ModelUsage
from app.services.turn_metrics import (
    current_clock,
    extract_token_usage,
    infer_model_identity,
)


def _chunk_text(chunk: Any) -> str:
    if isinstance(chunk, str):
        return chunk
    text_attr = getattr(chunk, "text", None)
    if isinstance(text_attr, str):
        return text_attr
    content = getattr(chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return ""


class ResponseGenerator:
    def __init__(self, model):
        self.model = model

    async def stream(
        self,
        question: str,
        history: str,
        sources: str,
        prompt: PromptTemplate = ANSWER_PROMPT,
    ):
        prompt_value = await prompt.ainvoke(
            {
                "question": question,
                "history": history,
                "sources": sources,
            }
        )
        input_tokens: int | None = None
        output_tokens: int | None = None
        try:
            async for chunk in self.model.astream(prompt_value):
                chunk_in, chunk_out = extract_token_usage(chunk)
                if chunk_in is not None:
                    input_tokens = chunk_in
                if chunk_out is not None:
                    output_tokens = chunk_out
                text = _chunk_text(chunk)
                if text:
                    yield text
        finally:
            clock = current_clock.get()
            if clock is not None:
                provider, model_name = infer_model_identity(self.model)
                clock.record_usage(
                    ModelUsage(
                        stage="answer",
                        provider=provider,
                        model=model_name,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                    )
                )
