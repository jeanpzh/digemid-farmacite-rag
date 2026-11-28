"""PostgreSQL Spanish FTS + normalized literal lexical retriever (#2)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
import math
from typing import Any

from langchain_core.documents import Document
from langsmith import traceable
from sqlalchemy import Engine, text

from app.services.hybrid_fusion import LiteralSignals, extract_literal_signals, stable_chunk_id
from app.services.turn_metrics import stage_if_active
from app.settings import settings

_STRICT_AND_SQL = text(
    """
    WITH q AS (
        SELECT websearch_to_tsquery('spanish', :core_query) AS tsq
    )
    SELECT
        e.langchain_id,
        e.content,
        e.collection,
        e.doc_hash,
        e.page,
        e.start_index,
        e.langchain_metadata,
        d.id AS document_id,
        d.filename,
        d.source_url,
        (
            ts_rank_cd(e.content_tsv, q.tsq, 32) * 2.0
            + CASE
                WHEN cardinality(CAST(:reg_patterns AS text[])) > 0
                     AND e.literal_text LIKE ANY (CAST(:reg_patterns AS text[]))
                THEN 1.5
                ELSE 0.0
              END
            + CASE
                WHEN cardinality(CAST(:strength_patterns AS text[])) > 0
                     AND e.literal_text LIKE ANY (CAST(:strength_patterns AS text[]))
                THEN 0.6
                ELSE 0.0
              END
        ) AS lexical_score
    FROM rag.langchain_embeddings e
    JOIN rag.documents d
      ON d.collection = e.collection
     AND d.doc_hash = e.doc_hash
    CROSS JOIN q
    WHERE e.collection = :collection
      AND d.publication = 'published'
      AND (
          (q.tsq <> ''::tsquery AND e.content_tsv @@ q.tsq)
          OR (
              cardinality(CAST(:reg_patterns AS text[])) > 0
              AND e.literal_text LIKE ANY (CAST(:reg_patterns AS text[]))
          )
      )
    ORDER BY lexical_score DESC, e.page ASC, e.start_index ASC
    LIMIT :limit
    """
)

_OVERLAP_FALLBACK_SQL = text(
    """
    WITH q_lexemes AS (
        SELECT array_agg(DISTINCT lexeme) AS arr
        FROM unnest(to_tsvector('spanish', :core_query)) AS t(lexeme, positions, weights)
    ),
    q AS (
        SELECT
            arr,
            CASE
                WHEN arr IS NULL OR cardinality(arr) = 0 THEN ''::tsquery
                ELSE to_tsquery('spanish', array_to_string(arr, ' | '))
            END AS or_tsq
        FROM q_lexemes
    )
    SELECT
        e.langchain_id,
        e.content,
        e.collection,
        e.doc_hash,
        e.page,
        e.start_index,
        e.langchain_metadata,
        d.id AS document_id,
        d.filename,
        d.source_url,
        (
            ts_rank_cd(e.content_tsv, q.or_tsq, 32)
            + (
                cardinality(
                    ARRAY(
                        SELECT unnest(q.arr)
                        INTERSECT
                        SELECT unnest(tsvector_to_array(e.content_tsv))
                    )
                )::double precision / GREATEST(cardinality(q.arr), 1)
            )
            + CASE
                WHEN cardinality(CAST(:strength_patterns AS text[])) > 0
                     AND e.literal_text LIKE ANY (CAST(:strength_patterns AS text[]))
                THEN 0.6
                ELSE 0.0
              END
        ) AS lexical_score
    FROM rag.langchain_embeddings e
    JOIN rag.documents d
      ON d.collection = e.collection
     AND d.doc_hash = e.doc_hash
    CROSS JOIN q
    WHERE e.collection = :collection
      AND d.publication = 'published'
      AND q.or_tsq <> ''::tsquery
      AND e.content_tsv @@ q.or_tsq
      AND cardinality(
          ARRAY(
              SELECT unnest(q.arr)
              INTERSECT
              SELECT unnest(tsvector_to_array(e.content_tsv))
          )
      ) >= :min_overlap
    ORDER BY lexical_score DESC, e.page ASC, e.start_index ASC
    LIMIT :limit
    """
)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _row_to_document(row: Any) -> Document:
    raw_meta = dict(row["langchain_metadata"] or {})
    chunk_id = str(row["langchain_id"])
    raw_meta.update(
        {
            "chunk_id": chunk_id,
            "collection": row["collection"],
            "doc_hash": row["doc_hash"],
            "page": row["page"],
            "start_index": row["start_index"],
            "filename": row["filename"],
            "source_url": row["source_url"],
            "document_id": str(row["document_id"]),
            "document_version": row["doc_hash"],
        }
    )
    return Document(
        id=chunk_id,
        page_content=str(row["content"]),
        metadata=raw_meta,
    )


class LexicalRetriever:
    """Runs Spanish FTS + normalized literal retrieval scoped to published docs."""

    def __init__(
        self,
        db_engine: Engine,
        *,
        collection: str = settings.vector_collection,
        k: int = settings.hybrid_candidate_limit,
    ):
        self.db_engine = db_engine
        self.collection = collection
        self.k = k

    async def retrieve_with_scores(
        self,
        queries: Sequence[str],
        *,
        k: int | None = None,
    ) -> list[tuple[Document, float]]:
        if not queries:
            return []
        limit = k or self.k
        with stage_if_active("lexical"):
            per_query = await asyncio.gather(
                *(
                    asyncio.to_thread(self._search_single, query, limit)
                    for query in queries
                )
            )

        best_by_chunk: dict[str, tuple[Document, float]] = {}
        for batch in per_query:
            for doc, score in batch:
                cid = stable_chunk_id(doc)
                previous = best_by_chunk.get(cid)
                if previous is None or score > previous[1]:
                    best_by_chunk[cid] = (doc, score)
        return sorted(best_by_chunk.values(), key=lambda item: item[1], reverse=True)

    @traceable(
        name="postgres_lexical_search",
        run_type="retriever",
        process_inputs=lambda inputs: {
            "query": inputs.get("query"),
            "limit": inputs.get("limit"),
        },
    )
    def _search_single(self, query: str, limit: int) -> list[tuple[Document, float]]:
        signals: LiteralSignals = extract_literal_signals(query)
        if not signals.core_query and not signals.regulatory_ids:
            return []

        reg_patterns = [f"%{_escape_like(item)}%" for item in signals.regulatory_ids]
        strength_patterns = [f"%{_escape_like(item)}%" for item in signals.strength_phrases]

        params = {
            "collection": self.collection,
            "core_query": signals.core_query,
            "reg_patterns": reg_patterns,
            "strength_patterns": strength_patterns,
            "limit": limit,
        }

        results: list[tuple[Document, float]] = []
        seen: set[str] = set()
        with self.db_engine.connect() as connection:
            rows = connection.execute(_STRICT_AND_SQL, params).mappings().all()
            for row in rows:
                doc = _row_to_document(row)
                cid = stable_chunk_id(doc)
                if cid in seen:
                    continue
                seen.add(cid)
                results.append((doc, float(row["lexical_score"])))

            # If strict AND returned fewer than `limit` and query has >= 3 content
            # tokens, supplement with thresholded stem overlap (>= 50% of stems, min 2)
            # so natural phrasing ("dosis máxima" vs "no exceda") still recalls
            # without letting out-of-domain single-word accidents through.
            token_count = len(signals.content_tokens)
            if len(results) < limit and token_count >= 3:
                min_overlap = max(2, math.ceil(token_count * 0.5))
                fallback_rows = connection.execute(
                    _OVERLAP_FALLBACK_SQL,
                    {
                        "collection": self.collection,
                        "core_query": signals.core_query,
                        "strength_patterns": strength_patterns,
                        "min_overlap": min_overlap,
                        "limit": limit,
                    },
                ).mappings().all()
                for row in fallback_rows:
                    doc = _row_to_document(row)
                    cid = stable_chunk_id(doc)
                    if cid in seen:
                        continue
                    seen.add(cid)
                    results.append((doc, float(row["lexical_score"])))
                    if len(results) >= limit:
                        break

        return results[:limit]
