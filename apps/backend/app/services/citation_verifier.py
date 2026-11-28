"""Claim-level citation verification against exact cited PDF passages (#1)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
import logging
import re
import time
from typing import Any, Literal

from langchain_core.prompts import PromptTemplate
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

CitationVerdictKind = Literal[
    "supported",
    "contradicted",
    "insufficient_evidence",
    "missing_citation",
    "unknown_citation",
    "unchecked",
]

_CITATION_LABEL_RE = re.compile(r"\[(S\d+)\]")
_MARKDOWN_HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_ABBREVIATION_PROTECT_RE = re.compile(
    r"\b(?:p\.\s*ej|ej|dr|dra|sr|sra|art|inc|num|n[°º]|d\.s|r\.d|max|máx|min|mín|aprox|etc|v\.o|mg|ml|kg)\.",
    re.IGNORECASE,
)
_REFUSAL_SUBSTRINGS = (
    "no encontré evidencia suficiente",
    "no tengo suficiente información",
    "consulte a un médico",
    "consulte con un médico",
    "consulte a su médico",
    "consulte a un profesional de la salud",
)


class CitationPassage(BaseModel):
    label: str = Field(pattern=r"^S\d+$")
    chunk_id: str = Field(default="")
    filename: str = Field(default="")
    page: int | None = None
    excerpt: str = Field(min_length=1)


class ClaimSpan(BaseModel):
    text: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    cited_labels: list[str] = Field(default_factory=list)


class CitationClaimVerdict(BaseModel):
    claim: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    cited_labels: list[str] = Field(default_factory=list)
    resolved_chunk_ids: list[str] = Field(default_factory=list)
    verdict: CitationVerdictKind
    reason: str
    suggested_label: str | None = None


class CitationVerificationReport(BaseModel):
    claims: list[CitationClaimVerdict] = Field(default_factory=list)
    supported_count: int = 0
    flagged_count: int = 0
    missing_citation_count: int = 0
    unknown_citation_count: int = 0
    unchecked_count: int = 0
    attribution_precision: float | None = None
    judge_model: str = ""
    latency_ms: float = 0.0


class _JudgeItem(BaseModel):
    index: int = Field(description="1-based index of the claim being evaluated.")
    verdict: Literal["supported", "contradicted", "insufficient_evidence"] = Field(
        description=(
            "supported ONLY if the claim is explicitly supported by the exact cited passage(s) "
            "listed for THIS claim (joint support across multiple listed passages is allowed). "
            "contradicted if the cited passage(s) state a different value, medicine, salt, or opposite rule. "
            "insufficient_evidence if the cited passage(s) do not contain enough evidence for the claim."
        )
    )
    reason: str = Field(description="Concise Spanish explanation grounded strictly in the cited passage(s).")


class _BatchJudgeOutput(BaseModel):
    verdicts: list[_JudgeItem] = Field(default_factory=list)


_CLAIM_TO_PASSAGE_PROMPT = PromptTemplate.from_template(
    """You are a strict pharmaceutical citation auditor for Peruvian DIGEMID drug leaflets.
You will receive numbered claims from an assistant answer. Each claim is paired ONLY with the
specific cited passage(s) that the answer attached to that claim.

Rules:
- Judge EACH claim STRICTLY against ITS OWN cited passage(s) listed right under that claim.
- Do NOT use outside medical knowledge and do NOT use passages from other claims.
- If multiple passages are listed for the SAME claim (e.g. [S1] and [S2]), they may support the claim jointly.
- Mark "supported" ONLY when the exact cited passage(s) explicitly entail the claim (dosage, salt, age limit, indication, contraindication).
- Mark "contradicted" when the cited passage(s) state a conflicting dose, age, medicine/salt, or opposite rule.
- Mark "insufficient_evidence" when the cited passage(s) do not mention the claimed fact (for example, if the citation points to the wrong page or section).
- Write each reason concisely in Spanish (1 short sentence).

User question: {question}

Claims to audit:
{items}"""
)


def _protect_abbreviations(text: str) -> str:
    """Replace sentence-non-ending periods with a placeholder of identical length."""
    chars = list(text)
    for match in _ABBREVIATION_PROTECT_RE.finditer(text):
        for idx in range(match.start(), match.end()):
            if chars[idx] == ".":
                chars[idx] = "\u0001"
    # Protect decimal numbers like 11.6 or 1.16
    for match in re.finditer(r"\d\.\d", text):
        chars[match.start() + 1] = "\u0001"
    return "".join(chars)


def _strip_citations(text: str) -> str:
    return re.sub(r"\s+", " ", _CITATION_LABEL_RE.sub("", text)).strip()


def _is_factual_candidate(clean_text: str) -> bool:
    if len(clean_text) < 12:
        return False
    lower = clean_text.lower()
    if any(phrase in lower for phrase in _REFUSAL_SUBSTRINGS) and len(clean_text) < 140:
        return False
    # Ignore pure headings/labels ending with ":" (e.g. "Posología y dosis:")
    if clean_text.endswith(":") and len(clean_text) < 80:
        return False
    return True


def extract_claim_spans(answer: str) -> list[ClaimSpan]:
    """Split a Spanish markdown answer into factual claim spans with exact offsets."""
    if not answer or not answer.strip():
        return []

    spans: list[ClaimSpan] = []
    line_offset = 0
    for raw_line in answer.splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        if not line.strip() or _MARKDOWN_HEADING_RE.match(line):
            line_offset += len(raw_line)
            continue

        # Strip leading markdown bullet / numbering prefix while keeping exact offset.
        prefix_match = _LIST_PREFIX_RE.match(line)
        body_start = prefix_match.end() if prefix_match else 0
        body = line[body_start:]
        protected = _protect_abbreviations(body)

        # Split sentences on . ! ? optionally followed by inline [S#] citations and whitespace.
        cursor = 0
        for match in re.finditer(r"[.!?](?:\s*\[S\d+\])*", protected):
            end_local = match.end()
            # Ensure we don't split inside a word if followed immediately by non-space non-bracket.
            if end_local < len(protected) and not protected[end_local].isspace():
                continue
            segment = body[cursor:end_local]
            trimmed = segment.strip()
            if trimmed:
                lead = len(segment) - len(segment.lstrip())
                abs_start = line_offset + body_start + cursor + lead
                abs_end = abs_start + len(trimmed)
                labels = list(dict.fromkeys(_CITATION_LABEL_RE.findall(trimmed)))
                clean = _strip_citations(trimmed)
                if _is_factual_candidate(clean):
                    spans.append(
                        ClaimSpan(
                            text=trimmed,
                            start=abs_start,
                            end=abs_end,
                            cited_labels=labels,
                        )
                    )
            cursor = end_local

        # Handle trailing segment (e.g., bullet without terminal period).
        remainder = body[cursor:]
        trimmed_rem = remainder.strip()
        if trimmed_rem:
            lead = len(remainder) - len(remainder.lstrip())
            abs_start = line_offset + body_start + cursor + lead
            abs_end = abs_start + len(trimmed_rem)
            labels = list(dict.fromkeys(_CITATION_LABEL_RE.findall(trimmed_rem)))
            clean = _strip_citations(trimmed_rem)
            if _is_factual_candidate(clean):
                spans.append(
                    ClaimSpan(
                        text=trimmed_rem,
                        start=abs_start,
                        end=abs_end,
                        cited_labels=labels,
                    )
                )

        line_offset += len(raw_line)

    return spans


def _find_best_alternative_label(
    claim_text: str,
    cited_labels: Sequence[str],
    passages_by_label: dict[str, CitationPassage],
) -> str | None:
    """Quick lexical overlap hint to spot when another retrieved passage likely holds the claim."""
    cited = set(cited_labels)
    claim_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9áéíóúüñ]+", _strip_citations(claim_text).lower())
        if len(tok) >= 4 or tok.isdigit()
    }
    if len(claim_tokens) < 2:
        return None

    best_label: str | None = None
    best_overlap = 0.0
    for label, passage in passages_by_label.items():
        if label in cited:
            continue
        passage_tokens = set(re.findall(r"[a-z0-9áéíóúüñ]+", passage.excerpt.lower()))
        overlap = len(claim_tokens & passage_tokens) / len(claim_tokens)
        if overlap >= 0.45 and overlap > best_overlap:
            best_overlap = overlap
            best_label = label
    return best_label


class CitationVerifier:
    """Verifies each factual claim against ONLY the exact passage(s) it cites."""

    def __init__(
        self,
        judge_model: Any | None = None,
        *,
        judge_model_name: str = "",
        timeout_seconds: float = 15.0,
    ):
        self.judge_model = judge_model
        self.judge_model_name = judge_model_name
        self.timeout_seconds = timeout_seconds

    async def verify(
        self,
        *,
        question: str,
        answer: str,
        citations: Sequence[CitationPassage],
        deterministic_only: bool = False,
    ) -> CitationVerificationReport:
        start_time = time.perf_counter()
        spans = extract_claim_spans(answer)
        passages_by_label = {c.label: c for c in citations}

        verdicts: list[CitationClaimVerdict | None] = [None] * len(spans)
        to_judge: list[tuple[int, ClaimSpan, list[CitationPassage]]] = []

        for idx, span in enumerate(spans):
            if not span.cited_labels:
                verdicts[idx] = CitationClaimVerdict(
                    claim=_strip_citations(span.text),
                    start=span.start,
                    end=span.end,
                    cited_labels=[],
                    resolved_chunk_ids=[],
                    verdict="missing_citation",
                    reason="La afirmación no incluye una etiqueta de cita [S#].",
                    suggested_label=_find_best_alternative_label(
                        span.text, [], passages_by_label
                    ),
                )
                continue

            unknown = [label for label in span.cited_labels if label not in passages_by_label]
            if unknown:
                verdicts[idx] = CitationClaimVerdict(
                    claim=_strip_citations(span.text),
                    start=span.start,
                    end=span.end,
                    cited_labels=list(span.cited_labels),
                    resolved_chunk_ids=[
                        passages_by_label[label].chunk_id
                        for label in span.cited_labels
                        if label in passages_by_label and passages_by_label[label].chunk_id
                    ],
                    verdict="unknown_citation",
                    reason=f"Cita inexistente o fuera de las fuentes recuperadas: {', '.join(unknown)}.",
                )
                continue

            resolved_passages = [passages_by_label[label] for label in span.cited_labels]
            to_judge.append((idx, span, resolved_passages))

        if to_judge:
            if deterministic_only or self.judge_model is None:
                for idx, span, resolved_passages in to_judge:
                    verdicts[idx] = CitationClaimVerdict(
                        claim=_strip_citations(span.text),
                        start=span.start,
                        end=span.end,
                        cited_labels=list(span.cited_labels),
                        resolved_chunk_ids=[p.chunk_id for p in resolved_passages if p.chunk_id],
                        verdict="unchecked",
                        reason="Etiqueta de cita válida; verificación semántica no ejecutada.",
                    )
            else:
                judged_map = await self._judge_claims(question, to_judge)
                for idx, span, resolved_passages in to_judge:
                    judged = judged_map.get(idx)
                    if judged is None:
                        verdicts[idx] = CitationClaimVerdict(
                            claim=_strip_citations(span.text),
                            start=span.start,
                            end=span.end,
                            cited_labels=list(span.cited_labels),
                            resolved_chunk_ids=[p.chunk_id for p in resolved_passages if p.chunk_id],
                            verdict="unchecked",
                            reason="El verificador de citas no estuvo disponible temporalmente.",
                        )
                    else:
                        suggested = None
                        if judged.verdict in ("insufficient_evidence", "contradicted"):
                            suggested = _find_best_alternative_label(
                                span.text, span.cited_labels, passages_by_label
                            )
                        verdicts[idx] = CitationClaimVerdict(
                            claim=_strip_citations(span.text),
                            start=span.start,
                            end=span.end,
                            cited_labels=list(span.cited_labels),
                            resolved_chunk_ids=[p.chunk_id for p in resolved_passages if p.chunk_id],
                            verdict=judged.verdict,
                            reason=judged.reason.strip() or "Verificado contra la fuente citada.",
                            suggested_label=suggested,
                        )

        final_claims = [v for v in verdicts if v is not None]
        supported_count = sum(1 for c in final_claims if c.verdict == "supported")
        missing_count = sum(1 for c in final_claims if c.verdict == "missing_citation")
        unknown_count = sum(1 for c in final_claims if c.verdict == "unknown_citation")
        unchecked_count = sum(1 for c in final_claims if c.verdict == "unchecked")
        flagged_count = sum(
            1
            for c in final_claims
            if c.verdict in ("contradicted", "insufficient_evidence", "missing_citation", "unknown_citation")
        )

        # Attribution precision = supported / (all claims with a definitive verdict, excluding unchecked).
        evaluated_count = len(final_claims) - unchecked_count
        attribution_precision = (
            round(supported_count / evaluated_count, 4) if evaluated_count > 0 else None
        )
        latency_ms = round((time.perf_counter() - start_time) * 1000.0, 1)

        return CitationVerificationReport(
            claims=final_claims,
            supported_count=supported_count,
            flagged_count=flagged_count,
            missing_citation_count=missing_count,
            unknown_citation_count=unknown_count,
            unchecked_count=unchecked_count,
            attribution_precision=attribution_precision,
            judge_model="" if deterministic_only else self.judge_model_name,
            latency_ms=latency_ms,
        )

    async def _judge_claims(
        self,
        question: str,
        items: list[tuple[int, ClaimSpan, list[CitationPassage]]],
    ) -> dict[int, _JudgeItem]:
        blocks: list[str] = []
        index_to_orig: dict[int, int] = {}
        for judge_idx, (orig_idx, span, passages) in enumerate(items, start=1):
            index_to_orig[judge_idx] = orig_idx
            passage_lines = []
            for p in passages:
                meta = f"{p.filename} p.{p.page}" if p.filename and p.page else p.filename or p.label
                passage_lines.append(f"  [{p.label}] ({meta}): {p.excerpt}")
            blocks.append(
                f"Claim {judge_idx}: {_strip_citations(span.text)}\n"
                f"Cited labels: {', '.join(span.cited_labels)}\n"
                f"Cited passage(s):\n" + "\n".join(passage_lines)
            )

        prompt_value = _CLAIM_TO_PASSAGE_PROMPT.format_prompt(
            question=question,
            items="\n\n".join(blocks),
        )
        structured = self.judge_model.with_structured_output(
            _BatchJudgeOutput,
            method="function_calling",
        )
        try:
            output = await asyncio.wait_for(
                structured.ainvoke(prompt_value),
                timeout=self.timeout_seconds,
            )
        except Exception as exc:
            logger.warning(
                "Citation verification judge failed (%s: %s); returning unchecked verdicts",
                type(exc).__name__,
                exc,
            )
            return {}

        if not isinstance(output, _BatchJudgeOutput):
            return {}

        result: dict[int, _JudgeItem] = {}
        for item in output.verdicts:
            orig_idx = index_to_orig.get(item.index)
            if orig_idx is not None:
                result[orig_idx] = item
        return result
