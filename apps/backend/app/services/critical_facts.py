"""Deterministic check of doses, intervals and ages against the golden reference.

RAGAS faithfulness only asks whether some retrieved context supports the answer, so
it scores 1.0 when the answer quotes another product's leaflet. These patterns come
from the reference answer. They detect missing or replaced facts, not extra wrong ones.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from pydantic import BaseModel, Field

_CITATION_RE = re.compile(r"\[S\d+\]")


class CriticalFact(BaseModel):
    label: str = Field(min_length=1)
    pattern: str = Field(min_length=1)


class CriticalFactsResult(BaseModel):
    passed: bool
    missing: list[str] = Field(default_factory=list)


def _normalize_answer(answer: str) -> str:
    decomposed = unicodedata.normalize("NFKD", _CITATION_RE.sub(" ", answer).lower())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    plain = re.sub(r"[*_`]", "", plain).replace("–", "-")
    return " ".join(plain.split())


def check_critical_facts(
    answer: str,
    facts: Sequence[CriticalFact],
) -> CriticalFactsResult | None:
    """Return None when the case declares no critical facts."""
    if not facts:
        return None
    normalized = _normalize_answer(answer)
    missing = [fact.label for fact in facts if not re.search(fact.pattern, normalized)]
    return CriticalFactsResult(passed=not missing, missing=missing)
