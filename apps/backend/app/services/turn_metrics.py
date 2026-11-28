"""Per-turn stage timing and cost estimation (feature #12).

YOU implement the parts marked TODO(you). Their contract is pinned by
tests/test_turn_metrics.py; run `uv run pytest tests/test_turn_metrics.py -q`.
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
import time
from typing import Any

from app.schemas.chat_events import ModelUsage


class StageClock:
    """Records timings and token usage for ONE chat turn.

    - `stage(name)`: context manager; stores how long the block took in
      `durations_ms[name]`. If the same name runs more than once, durations add up.
    - `mark(name)`: stores the time elapsed since the clock was created in
      `marks_ms[name]` (point-in-time events such as the first answer token).
      Only the first mark for a name is kept.
    - `record_usage(usage)`: appends one `ModelUsage` entry for the turn.

    All values are milliseconds as floats.
    """

    def __init__(self) -> None:
        self._started = time.perf_counter()
        self._durations_ms: dict[str, float] = {}
        self._marks_ms: dict[str, float] = {}
        self._usages: list[ModelUsage] = []

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            self._durations_ms[name] = self._durations_ms.get(name, 0.0) + elapsed_ms

    def mark(self, name: str) -> None:
        if name not in self._marks_ms:
            self._marks_ms[name] = (time.perf_counter() - self._started) * 1000.0

    def record_usage(self, usage: ModelUsage) -> None:
        self._usages.append(usage)

    @property
    def durations_ms(self) -> dict[str, float]:
        return dict(self._durations_ms)

    @property
    def marks_ms(self) -> dict[str, float]:
        return dict(self._marks_ms)

    @property
    def usages(self) -> list[ModelUsage]:
        return list(self._usages)


# The clock for the turn currently being handled. Set it in ChatService.stream
# so deeper layers (router, retriever) can record stages without new parameters.
current_clock: ContextVar[StageClock | None] = ContextVar(
    "current_turn_clock", default=None
)


@contextmanager
def stage_if_active(name: str) -> Iterator[None]:
    clock = current_clock.get()
    if clock is None:
        yield
        return
    with clock.stage(name):
        yield


def infer_model_identity(model: Any) -> tuple[str, str]:
    class_name = type(model).__name__.lower()
    if "bedrock" in class_name:
        provider = "bedrock"
    elif "groq" in class_name:
        provider = "groq"
    elif "ollama" in class_name:
        provider = "ollama"
    else:
        provider = getattr(model, "provider", None) or "unknown"

    model_name = (
        getattr(model, "model_id", None)
        or getattr(model, "model_name", None)
        or getattr(model, "model", None)
        or type(model).__name__
    )
    return str(provider), str(model_name)


def extract_token_usage(message: Any) -> tuple[int | None, int | None]:
    """Read (input_tokens, output_tokens) from a LangChain AIMessage or chunk."""
    if message is None:
        return None, None
    usage = getattr(message, "usage_metadata", None)
    if isinstance(usage, dict):
        inp = usage.get("input_tokens")
        out = usage.get("output_tokens")
        if inp is not None or out is not None:
            return (
                int(inp) if inp is not None else None,
                int(out) if out is not None else None,
            )
    resp_meta = getattr(message, "response_metadata", None)
    if isinstance(resp_meta, dict):
        token_usage = resp_meta.get("usage") or resp_meta.get("token_usage")
        if isinstance(token_usage, dict):
            inp = token_usage.get("inputTokens") or token_usage.get("prompt_tokens") or token_usage.get("input_tokens")
            out = token_usage.get("outputTokens") or token_usage.get("completion_tokens") or token_usage.get("output_tokens")
            if inp is not None or out is not None:
                return (
                    int(inp) if inp is not None else None,
                    int(out) if out is not None else None,
                )
    return None, None

# USD per 1M tokens: (provider, model) -> (input_price, output_price).
# Standard US on-demand Bedrock rates (us-east-2 / US cross-region inference profiles).
PRICING_DATE: str | None = "2026-11-28"
PRICES_PER_MILLION: dict[tuple[str, str], tuple[float, float]] = {
    ("bedrock", "us.amazon.nova-micro-v1:0"): (0.035, 0.14),
    ("bedrock", "amazon.nova-micro-v1:0"): (0.035, 0.14),
    ("bedrock", "us.amazon.nova-lite-v1:0"): (0.06, 0.24),
    ("bedrock", "amazon.nova-lite-v1:0"): (0.06, 0.24),
    ("bedrock", "us.amazon.nova-2-lite-v1:0"): (0.30, 2.50),
    ("bedrock", "amazon.nova-2-lite-v1:0"): (0.30, 2.50),
    ("bedrock", "amazon.titan-embed-text-v2:0"): (0.02, 0.0),
}

# USD per request for query-billed models (e.g., Bedrock Rerank: $2/1k Cohere, $1/1k Amazon).
PER_REQUEST_PRICES_USD: dict[tuple[str, str], float] = {
    ("bedrock", "cohere.rerank-v3-5:0"): 0.002,
    ("bedrock", "amazon.rerank-v1:0"): 0.001,
}


def estimate_cost_usd(
    usages: Sequence[ModelUsage],
    prices: dict[tuple[str, str], tuple[float, float]] = PRICES_PER_MILLION,
    request_prices: dict[tuple[str, str], float] = PER_REQUEST_PRICES_USD,
) -> float | None:
    """Estimated USD cost of the given model calls.

    Returns None ("unknown") if ANY call has unknown token counts or a model
    missing from `prices`/`request_prices`: a partial sum would look precise
    but be wrong. An empty list costs 0.0.
    """
    total = 0.0
    for usage in usages:
        key = (usage.provider, usage.model)
        if usage.requests is not None and key in request_prices:
            total += usage.requests * request_prices[key]
            continue
        if usage.input_tokens is None or usage.output_tokens is None:
            return None
        rate = prices.get(key)
        if rate is None:
            return None
        input_price, output_price = rate
        total += (usage.input_tokens * input_price + usage.output_tokens * output_price) / 1_000_000
    return total
