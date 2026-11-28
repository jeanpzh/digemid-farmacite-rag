"""Amazon Bedrock cross-encoder reranker with timeout fallback (#2)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
import logging
import time
from typing import Any

import boto3
from langchain_core.documents import Document
from langsmith import traceable

from app.schemas.chat_events import ModelUsage
from app.services.turn_metrics import current_clock, stage_if_active
from app.settings import settings

logger = logging.getLogger(__name__)

# Cap document text passed to Bedrock rerank API (Cohere Rerank 3.5 supports up to 4096 tokens,
# and our DIGEMID chunks are ~1000 chars; 2500 chars keeps payload compact and fast).
_MAX_RERANK_DOC_CHARS = 2_500


@dataclass(frozen=True)
class RerankResult:
    documents: list[Document]
    scores: list[float | None]
    used_fallback: bool
    latency_ms: float


def format_document_for_rerank(document: Document) -> str:
    filename = str(document.metadata.get("filename") or "").strip()
    page = document.metadata.get("page")
    header_parts = []
    if filename:
        header_parts.append(filename)
    if isinstance(page, int):
        header_parts.append(f"p.{page + 1}")
    prefix = f"[{' | '.join(header_parts)}]\n" if header_parts else ""
    body = document.page_content.strip()
    return f"{prefix}{body}"[:_MAX_RERANK_DOC_CHARS]


class BedrockReranker:
    """Reranks a capped shortlist via Bedrock `bedrock-agent-runtime` Rerank API.

    Preserves exact original `Document` instances (and chunk IDs) and falls back
    to the incoming fused order on timeout or provider error.
    """

    def __init__(
        self,
        *,
        model_id: str = settings.reranker_model,
        region_name: str = settings.reranker_region,
        shortlist_size: int = settings.reranker_shortlist_size,
        timeout_seconds: float = settings.reranker_timeout_seconds,
        credentials_profile_name: str | None = settings.aws_profile,
        client: Any | None = None,
    ):
        self.model_id = model_id
        self.region_name = region_name
        self.shortlist_size = shortlist_size
        self.timeout_seconds = timeout_seconds
        self.credentials_profile_name = credentials_profile_name
        self._client = client
        self.total_calls = 0
        self.fallback_calls = 0

    @property
    def model_arn(self) -> str:
        return f"arn:aws:bedrock:{self.region_name}::foundation-model/{self.model_id}"

    @property
    def fallback_rate(self) -> float:
        if self.total_calls == 0:
            return 0.0
        return self.fallback_calls / self.total_calls

    def _get_client(self) -> Any:
        if self._client is None:
            session = (
                boto3.Session(profile_name=self.credentials_profile_name)
                if self.credentials_profile_name
                else boto3.Session()
            )
            self._client = session.client(
                "bedrock-agent-runtime",
                region_name=self.region_name,
            )
        return self._client

    def _invoke_sync(
        self,
        query: str,
        shortlist: Sequence[Document],
        top_n: int,
    ) -> list[dict[str, Any]]:
        sources = [
            {
                "type": "INLINE",
                "inlineDocumentSource": {
                    "type": "TEXT",
                    "textDocument": {
                        "text": format_document_for_rerank(doc),
                    },
                },
            }
            for doc in shortlist
        ]
        response = self._get_client().rerank(
            queries=[{"type": "TEXT", "textQuery": {"text": query}}],
            sources=sources,
            rerankingConfiguration={
                "type": "BEDROCK_RERANKING_MODEL",
                "bedrockRerankingConfiguration": {
                    "modelConfiguration": {
                        "modelArn": self.model_arn,
                    },
                    "numberOfResults": min(top_n, len(shortlist)),
                },
            },
        )
        return list(response.get("results", []))

    @traceable(
        name="bedrock_rerank",
        run_type="retriever",
        process_inputs=lambda inputs: {
            "query": inputs.get("query"),
            "candidate_count": len(inputs.get("documents", ())),
            "top_n": inputs.get("top_n"),
        },
    )
    async def rerank(
        self,
        query: str,
        documents: Sequence[Document],
        *,
        top_n: int,
    ) -> RerankResult:
        shortlist = list(documents[: self.shortlist_size])
        if not shortlist or top_n <= 0:
            return RerankResult(documents=[], scores=[], used_fallback=False, latency_ms=0.0)
        if len(shortlist) == 1:
            return RerankResult(
                documents=shortlist[:top_n],
                scores=[None],
                used_fallback=False,
                latency_ms=0.0,
            )

        self.total_calls += 1
        start = time.perf_counter()
        with stage_if_active("rerank"):
            try:
                raw_results = await asyncio.wait_for(
                    asyncio.to_thread(self._invoke_sync, query, shortlist, top_n),
                    timeout=self.timeout_seconds,
                )
            except Exception as exc:
                self.fallback_calls += 1
                latency_ms = (time.perf_counter() - start) * 1000.0
                logger.warning(
                    "Bedrock rerank failed (%s: %s); falling back to fused order",
                    type(exc).__name__,
                    exc,
                )
                return RerankResult(
                    documents=shortlist[:top_n],
                    scores=[None] * min(top_n, len(shortlist)),
                    used_fallback=True,
                    latency_ms=latency_ms,
                )

        latency_ms = (time.perf_counter() - start) * 1000.0
        clock = current_clock.get()
        if clock is not None:
            clock.record_usage(
                ModelUsage(
                    stage="rerank",
                    provider="bedrock",
                    model=self.model_id,
                    input_tokens=0,
                    output_tokens=0,
                    requests=1,
                )
            )

        ordered_docs: list[Document] = []
        ordered_scores: list[float | None] = []
        seen_indices: set[int] = set()
        for item in raw_results:
            idx = item.get("index")
            if not isinstance(idx, int) or idx < 0 or idx >= len(shortlist) or idx in seen_indices:
                continue
            seen_indices.add(idx)
            ordered_docs.append(shortlist[idx])
            score = item.get("relevanceScore")
            ordered_scores.append(float(score) if score is not None else None)
            if len(ordered_docs) >= top_n:
                break

        if not ordered_docs:
            self.fallback_calls += 1
            return RerankResult(
                documents=shortlist[:top_n],
                scores=[None] * min(top_n, len(shortlist)),
                used_fallback=True,
                latency_ms=latency_ms,
            )

        return RerankResult(
            documents=ordered_docs,
            scores=ordered_scores,
            used_fallback=False,
            latency_ms=latency_ms,
        )
