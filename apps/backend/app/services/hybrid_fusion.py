"""Pure helpers for literal text normalization, chunk identity, and RRF fusion (#2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re
import unicodedata

from langchain_core.documents import Document

_SPANISH_FILLER_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "al",
        "ante",
        "bajo",
        "como",
        "con",
        "contra",
        "cual",
        "cuales",
        "cuando",
        "cuanta",
        "cuantas",
        "cuanto",
        "cuantos",
        "de",
        "debe",
        "deben",
        "del",
        "desde",
        "donde",
        "el",
        "ella",
        "ellas",
        "ellos",
        "en",
        "entre",
        "era",
        "es",
        "esa",
        "esas",
        "ese",
        "esos",
        "esta",
        "estan",
        "este",
        "estos",
        "fue",
        "hace",
        "hay",
        "la",
        "las",
        "le",
        "les",
        "lo",
        "los",
        "mas",
        "me",
        "mi",
        "mis",
        "nos",
        "o",
        "para",
        "pero",
        "por",
        "puede",
        "pueden",
        "puedo",
        "que",
        "quien",
        "quienes",
        "se",
        "si",
        "sin",
        "sirve",
        "sirven",
        "sobre",
        "son",
        "su",
        "sus",
        "tiene",
        "tienen",
        "un",
        "una",
        "unas",
        "uno",
        "unos",
        "y",
    }
)

# Peruvian regulatory/normative identifiers & DIGEMID registration codes.
_REGULATORY_ID_RE = re.compile(
    r"\b(?:ds[-\s]*\d{1,4}[-\s]*\d{4}[-\s]*[a-z]{1,4}|ley\s*(?:n[°º]?\s*)?\d{4,6}|r\.?d\.?\s*(?:n[°º]?\s*)?\d{1,5}[-\s]*\d{4}|[a-z]{1,3}-\d{4,6})\b",
    re.IGNORECASE,
)

# Dose/strength literals like "10 mg/g", "11.6 mg/g", "30 mg/5 ml", "240 mg", "1%".
_STRENGTH_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mg\s*/\s*\d*\s*ml|mg\s*/\s*g|mg\s*/\s*ml|mcg|mg|g|ml|l|%)\b",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")


@dataclass(frozen=True)
class LiteralSignals:
    normalized_query: str
    core_query: str
    content_tokens: tuple[str, ...]
    regulatory_ids: tuple[str, ...]
    strength_phrases: tuple[str, ...]


@dataclass(frozen=True)
class FusedCandidate:
    chunk_id: str
    document: Document
    rrf_score: float
    vector_rank: int | None = None
    lexical_rank: int | None = None
    vector_distance: float | None = None
    lexical_score: float | None = None


def normalize_literal_text(raw: str) -> str:
    """Mirror SQL `rag.normalize_literal_text` for deterministic lexical matching."""
    text = raw or ""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    text = re.sub(r"[_]+", " ", text)
    text = re.sub(r"(\d),(\d)", r"\1.\2", text)
    text = re.sub(r"([a-z])(\d)", r"\1 \2", text)
    text = re.sub(r"(\d)(mg|mcg|g|ml|l)(?![a-z])", r"\1 \2", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def extract_literal_signals(query: str) -> LiteralSignals:
    """Extract normalized FTS terms plus exact regulatory ID and strength literals."""
    normalized = normalize_literal_text(query)

    reg_ids: list[str] = []
    for match in _REGULATORY_ID_RE.finditer(normalized):
        token = re.sub(r"\s+", " ", match.group(0)).strip()
        if token and token not in reg_ids:
            reg_ids.append(token)
        # Also normalize "ds 020 2024 sa" -> "ds-020-2024-sa" for filename matching.
        if token.startswith("ds "):
            hyphenated = token.replace(" ", "-")
            if hyphenated not in reg_ids:
                reg_ids.append(hyphenated)
        if token.startswith("ley "):
            digits = re.search(r"\d{4,6}", token)
            if digits:
                for variant in (f"ley {digits.group(0)}", f"ley-{digits.group(0)}"):
                    if variant not in reg_ids:
                        reg_ids.append(variant)

    strengths: list[str] = []
    for match in _STRENGTH_RE.finditer(normalized):
        phrase = re.sub(r"\s*/\s*", "/", match.group(0))
        phrase = re.sub(r"\s+", " ", phrase).strip()
        if phrase and phrase not in strengths:
            strengths.append(phrase)

    raw_tokens = _TOKEN_RE.findall(normalized)
    content_tokens: list[str] = []
    for token in raw_tokens:
        if token in _SPANISH_FILLER_WORDS:
            continue
        if len(token) == 1 and not token.isdigit():
            continue
        if token not in content_tokens:
            content_tokens.append(token)

    core_query = " ".join(content_tokens) if content_tokens else normalized
    return LiteralSignals(
        normalized_query=normalized,
        core_query=core_query,
        content_tokens=tuple(content_tokens),
        regulatory_ids=tuple(reg_ids),
        strength_phrases=tuple(strengths),
    )


def stable_chunk_id(document: Document) -> str:
    """Return a deterministic identifier for chunk-level deduplication across branches."""
    if document.id:
        return str(document.id)
    meta_chunk_id = document.metadata.get("chunk_id")
    if meta_chunk_id:
        return str(meta_chunk_id)
    doc_hash = document.metadata.get("doc_hash", "")
    filename = document.metadata.get("filename", "")
    page = document.metadata.get("page", "")
    start_index = document.metadata.get("start_index", "")
    return f"{doc_hash or filename}:{page}:{start_index}:{document.page_content}"


def reciprocal_rank_fusion(
    vector_results: Sequence[tuple[Document, float]],
    lexical_results: Sequence[tuple[Document, float]],
    *,
    k: int = 60,
    vector_weight: float = 1.0,
    lexical_weight: float = 1.0,
    limit: int | None = None,
) -> list[FusedCandidate]:
    """Fuse ranked vector and lexical candidates via Reciprocal Rank Fusion (RRF).

    Both input lists are assumed to be pre-sorted best-first (lowest distance for
    vector, highest score for lexical) and are deduplicated by `stable_chunk_id`
    before assigning 1-based ranks.
    """
    if k < 1:
        raise ValueError("RRF constant k must be >= 1")

    # Deduplicate each branch independently, keeping best (first) rank per chunk.
    vector_dedup: list[tuple[str, Document, float]] = []
    seen_vector: set[str] = set()
    for doc, distance in vector_results:
        cid = stable_chunk_id(doc)
        if cid in seen_vector:
            continue
        seen_vector.add(cid)
        vector_dedup.append((cid, doc, float(distance)))

    lexical_dedup: list[tuple[str, Document, float]] = []
    seen_lexical: set[str] = set()
    for doc, score in lexical_results:
        cid = stable_chunk_id(doc)
        if cid in seen_lexical:
            continue
        seen_lexical.add(cid)
        lexical_dedup.append((cid, doc, float(score)))

    fused: dict[str, dict[str, object]] = {}

    for rank, (cid, doc, distance) in enumerate(vector_dedup, start=1):
        entry = fused.setdefault(
            cid,
            {
                "document": doc,
                "rrf_score": 0.0,
                "vector_rank": None,
                "lexical_rank": None,
                "vector_distance": None,
                "lexical_score": None,
            },
        )
        entry["rrf_score"] = float(entry["rrf_score"]) + vector_weight / (k + rank)
        entry["vector_rank"] = rank
        entry["vector_distance"] = distance

    for rank, (cid, doc, score) in enumerate(lexical_dedup, start=1):
        entry = fused.get(cid)
        if entry is None:
            entry = {
                "document": doc,
                "rrf_score": 0.0,
                "vector_rank": None,
                "lexical_rank": None,
                "vector_distance": None,
                "lexical_score": None,
            }
            fused[cid] = entry
        else:
            # Prefer whichever copy already carries richer metadata (e.g. filename).
            existing_doc: Document = entry["document"]  # type: ignore[assignment]
            if not existing_doc.metadata.get("filename") and doc.metadata.get("filename"):
                entry["document"] = doc
        entry["rrf_score"] = float(entry["rrf_score"]) + lexical_weight / (k + rank)
        entry["lexical_rank"] = rank
        entry["lexical_score"] = score

    candidates = [
        FusedCandidate(
            chunk_id=cid,
            document=entry["document"],  # type: ignore[arg-type]
            rrf_score=float(entry["rrf_score"]),
            vector_rank=entry["vector_rank"],  # type: ignore[arg-type]
            lexical_rank=entry["lexical_rank"],  # type: ignore[arg-type]
            vector_distance=entry["vector_distance"],  # type: ignore[arg-type]
            lexical_score=entry["lexical_score"],  # type: ignore[arg-type]
        )
        for cid, entry in fused.items()
    ]

    def _sort_key(candidate: FusedCandidate) -> tuple[float, int, str]:
        best_rank = min(
            r for r in (candidate.vector_rank, candidate.lexical_rank) if r is not None
        )
        return (-candidate.rrf_score, best_rank, candidate.chunk_id)

    candidates.sort(key=_sort_key)
    if limit is not None:
        return candidates[:limit]
    return candidates
