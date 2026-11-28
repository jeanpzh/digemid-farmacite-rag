import asyncio
from collections.abc import Sequence
import time

from langchain_core.documents import Document
from langchain_core.vectorstores import VectorStore, VectorStoreRetriever
from langsmith import traceable
from sqlalchemy import select

from app.models.document import Document as SourceDocument
from app.services.turn_metrics import stage_if_active
from app.settings import settings

class VectorRetriever:
    def __init__(
        self,
        vector_store: VectorStore,
        k: int = 5,
        collection: str = settings.vector_collection,
        metadata_engine=None,
        metadata_cache_ttl_seconds: float = settings.metadata_cache_ttl_seconds,
    ):
        self.k = k
        self.vector_store = vector_store
        self.collection = collection
        self.metadata_engine = metadata_engine
        self.metadata_cache_ttl_seconds = metadata_cache_ttl_seconds
        self._metadata_cache: dict[str, tuple[float, dict]] = {}
        self._collection_cache_expires_at: float = 0.0

    def as_retriever(self) -> VectorStoreRetriever:
        return self.vector_store.as_retriever(
            search_type="similarity",
            search_kwargs={
                "k": self.k,
                "filter": {"collection": self.collection},
            },
        )

    async def retrieve_with_scores(
        self,
        queries: Sequence[str],
        *,
        k: int | None = None,
    ) -> list[tuple[Document, float]]:
        if not queries:
            return []
        limit = k or self.k

        embeddings = getattr(self.vector_store, "embeddings", None)
        search_by_vector = getattr(
            self.vector_store,
            "asimilarity_search_with_score_by_vector",
            None,
        )
        embed_documents = getattr(embeddings, "aembed_documents", None)
        if embeddings is None or search_by_vector is None or embed_documents is None:
            raw = await self._retrieve_without_batching(queries, k=limit)
            return await self.filter_published(raw)

        with stage_if_active("embedding"):
            query_embeddings = await _embed_queries(
                embeddings=embeddings,
                queries=queries,
            )
        with stage_if_active("pgvector"):
            results = await asyncio.gather(
                *(
                    _search_by_vector(
                        vector_store=self.vector_store,
                        embedding=embedding,
                        query=query,
                        k=limit,
                        collection=self.collection,
                        query_index=index,
                    )
                    for index, (query, embedding) in enumerate(
                        zip(queries, query_embeddings, strict=True)
                    )
                )
            )
        flattened = [item for result in results for item in result]
        return await self.filter_published(flattened)

    async def _retrieve_without_batching(
        self,
        queries: Sequence[str],
        *,
        k: int | None = None,
    ) -> list[tuple[Document, float]]:
        limit = k or self.k
        with stage_if_active("pgvector"):
            results = await asyncio.gather(
                *(
                    _search_by_text(
                        vector_store=self.vector_store,
                        query=query,
                        k=limit,
                        collection=self.collection,
                        query_index=index,
                    )
                    for index, query in enumerate(queries)
                )
            )
        return [item for result in results for item in result]

    async def _ensure_published_cache(self) -> set[str] | None:
        if self.metadata_engine is None:
            return None
        now = time.monotonic()
        if self.metadata_cache_ttl_seconds > 0:
            if self._collection_cache_expires_at <= now:
                collection_rows = await asyncio.to_thread(
                    self._load_collection_metadata
                )
                expires_at = time.monotonic() + self.metadata_cache_ttl_seconds
                self._metadata_cache = {
                    doc_hash: (expires_at, row)
                    for doc_hash, row in collection_rows.items()
                }
                self._collection_cache_expires_at = expires_at
            return set(self._metadata_cache.keys())
        collection_rows = await asyncio.to_thread(self._load_collection_metadata)
        return set(collection_rows.keys())

    async def filter_published(
        self, results: list[tuple[Document, float]]
    ) -> list[tuple[Document, float]]:
        """Exclude review/archived chunks using the published-document set."""
        if not results or self.metadata_engine is None:
            return results
        published_hashes = await self._ensure_published_cache()
        if published_hashes is None:
            return results
        return [
            (doc, score)
            for doc, score in results
            if not doc.metadata.get("doc_hash")
            or str(doc.metadata["doc_hash"]) in published_hashes
        ]

    async def enrich_documents(self, documents):
        if not documents or self.metadata_engine is None:
            return documents

        with stage_if_active("enrich"):
            return await self._enrich_documents_inner(documents)

    async def _enrich_documents_inner(self, documents):

        doc_hashes = {
            str(document.metadata["doc_hash"])
            for document in documents
            if document.metadata.get("doc_hash")
        }
        if not doc_hashes:
            return documents

        now = time.monotonic()
        source_metadata: dict[str, dict] = {}
        missing_hashes: set[str] = set()
        if self.metadata_cache_ttl_seconds > 0:
            if self._collection_cache_expires_at <= now:
                collection_rows = await asyncio.to_thread(
                    self._load_collection_metadata
                )
                expires_at = time.monotonic() + self.metadata_cache_ttl_seconds
                self._metadata_cache = {
                    doc_hash: (expires_at, row)
                    for doc_hash, row in collection_rows.items()
                }
                self._collection_cache_expires_at = expires_at
                now = time.monotonic()

            for doc_hash in doc_hashes:
                cached = self._metadata_cache.get(doc_hash)
                if cached is not None and cached[0] > now:
                    source_metadata[doc_hash] = cached[1]
                else:
                    missing_hashes.add(doc_hash)
        else:
            missing_hashes = doc_hashes

        if missing_hashes:
            fetched = await asyncio.to_thread(
                self._load_source_metadata,
                missing_hashes,
            )
            expires_at = time.monotonic() + self.metadata_cache_ttl_seconds
            for doc_hash, row in fetched.items():
                source_metadata[doc_hash] = row
                if self.metadata_cache_ttl_seconds > 0:
                    self._metadata_cache[doc_hash] = (expires_at, row)

        for document in documents:
            source = source_metadata.get(str(document.metadata.get("doc_hash")))
            if source is None:
                continue
            document.metadata["filename"] = source["filename"]
            document.metadata["source_url"] = source["source_url"]
            document.metadata["document_id"] = str(source["id"])
            document.metadata["document_version"] = source["doc_hash"]
        return documents

    @traceable(
        name="metadata_collection_preload",
        run_type="tool",
    )
    def _load_collection_metadata(self) -> dict[str, dict]:
        statement = select(
            SourceDocument.id,
            SourceDocument.doc_hash,
            SourceDocument.filename,
            SourceDocument.source_url,
        ).where(
            SourceDocument.collection == self.collection,
            SourceDocument.publication == "published",
        )
        with self.metadata_engine.connect() as connection:
            rows = connection.execute(statement).mappings()
            return {row["doc_hash"]: dict(row) for row in rows}

    @traceable(
        name="metadata_query",
        run_type="tool",
        process_inputs=lambda inputs: {
            "doc_hash_count": len(inputs.get("doc_hashes", ())),
        },
    )
    def _load_source_metadata(self, doc_hashes: set[str]) -> dict[str, dict]:
        statement = select(
            SourceDocument.id,
            SourceDocument.doc_hash,
            SourceDocument.filename,
            SourceDocument.source_url,
        ).where(
            SourceDocument.collection == self.collection,
            SourceDocument.doc_hash.in_(doc_hashes),
        )
        with self.metadata_engine.connect() as connection:
            rows = connection.execute(statement).mappings()
            return {row["doc_hash"]: dict(row) for row in rows}


@traceable(
    name="query_embedding_batch",
    run_type="embedding",
    process_inputs=lambda inputs: {
        "query_count": len(inputs.get("queries", ())),
    },
)
async def _embed_queries(*, embeddings, queries: Sequence[str]):
    return await embeddings.aembed_documents(list(queries))


@traceable(
    name="pgvector_search",
    run_type="retriever",
    process_inputs=lambda inputs: {
        "query": inputs.get("query"),
        "query_index": inputs.get("query_index"),
        "k": inputs.get("k"),
    },
)
async def _search_by_vector(
    *,
    vector_store,
    embedding,
    query: str,
    k: int,
    collection: str,
    query_index: int,
):
    return await vector_store.asimilarity_search_with_score_by_vector(
        embedding,
        k=k,
        filter={"collection": collection},
    )


@traceable(
    name="pgvector_search",
    run_type="retriever",
    process_inputs=lambda inputs: {
        "query": inputs.get("query"),
        "query_index": inputs.get("query_index"),
        "k": inputs.get("k"),
    },
)
async def _search_by_text(
    *,
    vector_store,
    query: str,
    k: int,
    collection: str,
    query_index: int,
):
    return await vector_store.asimilarity_search_with_score(
        query,
        k=k,
        filter={"collection": collection},
    )
