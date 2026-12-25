"""Structured LLM router that resolves conversational references into one search route."""

import logging
import re
from typing import Any, TypeVar

from langchain_core.prompts import PromptTemplate
from langsmith import traceable
from pydantic import BaseModel, Field

from app.configs.prompts import QUERY_ROUTER_PROMPT
from app.schemas.chat_events import ModelUsage
from app.services.turn_metrics import (
    current_clock,
    extract_token_usage,
    infer_model_identity,
    stage_if_active,
)

logger = logging.getLogger(__name__)


class QueryRoute(BaseModel):
    search_query: str = Field(
        description=(
            "Single standalone Spanish search query with conversation references resolved."
        )
    )
    medicines: list[str] = Field(
        default_factory=list,
        description="Medicine names or active ingredients mentioned or referenced.",
    )
    intent: str = Field(
        default="general",
        description=(
            "Short clinical intent in snake_case (e.g. maximum_dose, dosage, "
            "contraindications, adverse_effects, interactions, comparison, general)."
        ),
    )


def _select_structured_method(model: Any) -> tuple[str, dict[str, Any]]:
    class_name = type(model).__name__
    if class_name == "ChatGroq":
        return "json_schema", {"strict": True}
    return "function_calling", {}


_Schema = TypeVar("_Schema", bound=BaseModel)


def parse_json_reply(raw_msg: Any, schema: type[_Schema]) -> _Schema:
    raw_text = str(getattr(raw_msg, "content", raw_msg)).strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw_text, re.DOTALL)
    if fenced:
        raw_text = fenced.group(1)
    else:
        start = raw_text.find("{")
        end = raw_text.rfind("}")
        if start != -1 and end > start:
            raw_text = raw_text[start : end + 1]
    return schema.model_validate_json(raw_text)


def _normalize_route(raw: QueryRoute | dict[str, Any], fallback_question: str) -> QueryRoute:
    route = raw if isinstance(raw, QueryRoute) else QueryRoute.model_validate(raw)
    raw_query = route.search_query.strip()
    if raw_query and "_" in raw_query and " " not in raw_query:
        raw_query = raw_query.replace("_", " ").strip()
    search_query = raw_query or fallback_question.strip()

    medicines: list[str] = []
    seen: set[str] = set()
    for item in route.medicines:
        cleaned = " ".join(str(item).strip().split())
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            medicines.append(cleaned)

    intent = "_".join(route.intent.strip().lower().split()) or "general"
    return QueryRoute(search_query=search_query, medicines=medicines, intent=intent)


class QueryRouter:
    """Calls a small LLM once per turn to produce a validated QueryRoute."""

    def __init__(
        self,
        model: Any,
        prompt: PromptTemplate = QUERY_ROUTER_PROMPT,
    ):
        self.model = model
        self.prompt = prompt
        self._structured_model: Any | None = None

    def _get_structured_model(self) -> Any:
        if self._structured_model is None:
            method, kwargs = _select_structured_method(self.model)
            self._structured_model = self.model.with_structured_output(
                QueryRoute,
                method=method,
                include_raw=True,
                **kwargs,
            )
        return self._structured_model

    @traceable(name="query_router", run_type="chain")
    async def route(self, question: str, history: str = "") -> QueryRoute:
        fallback = question.strip()
        if not fallback:
            return QueryRoute(search_query="", medicines=[], intent="general")

        try:
            with stage_if_active("router"):
                prompt_value = await self.prompt.ainvoke(
                    {
                        "question": fallback,
                        "history": history.strip() or "(sin historial)",
                    }
                )
                result = await self._get_structured_model().ainvoke(prompt_value)

            raw_message = None
            parsed = result
            if isinstance(result, dict) and "parsed" in result and "raw" in result:
                raw_message = result.get("raw")
                if result.get("parsing_error") is not None and result.get("parsed") is None:
                    raise result["parsing_error"]
                parsed = result["parsed"]

            clock = current_clock.get()
            if clock is not None:
                provider, model_name = infer_model_identity(self.model)
                input_tokens, output_tokens = extract_token_usage(raw_message)
                clock.record_usage(
                    ModelUsage(
                        stage="router",
                        provider=provider,
                        model=model_name,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                    )
                )

            return _normalize_route(parsed, fallback)
        except Exception:
            logger.warning(
                "QueryRouter failed; falling back to original question",
                exc_info=True,
            )
            return QueryRoute(search_query=fallback, medicines=[], intent="general")
