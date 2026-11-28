"""Unit tests for hybrid search, RRF fusion, publication filtering, and reranking (#2)."""

import asyncio
import time

import pytest
from langchain_core.documents import Document

from app.schemas.chat_events import ModelUsage
from app.services._multiquery_retriever import MultiqueryRetriever
from app.services.hybrid_fusion import (
    extract_literal_signals,
    normalize_literal_text,
    reciprocal_rank_fusion,
    stable_chunk_id,
)
from app.services.query_router import QueryRoute
from app.services.reranker import BedrockReranker
from app.services.turn_metrics import StageClock, current_clock, estimate_cost_usd
from app.services.vector_retriever import VectorRetriever


def test_normalize_literal_text_handles_accents_decimals_and_units():
    assert normalize_literal_text("DICLOFENACO DIETILAMINA 11,6mg/g Gel") == (
        "diclofenaco dietilamina 11.6 mg/g gel"
    )
    assert normalize_literal_text("DICLOFENACO_SODICO_Gel") == "diclofenaco sodico gel"
    assert normalize_literal_text("SIMETICONA240_CAPSULA") == "simeticona 240 capsula"
    assert normalize_literal_text("DS-020-2024-SA") == "ds-020-2024-sa"
    assert normalize_literal_text("Paracetamol 500mg / 5mL") == "paracetamol 500 mg / 5 ml"


def test_extract_literal_signals_finds_regulatory_ids_and_strengths():
    reg = extract_literal_signals("¿Qué establece el DS-020-2024-SA sobre la Ley 29459?")
    assert "ds-020-2024-sa" in reg.regulatory_ids
    assert "ley 29459" in reg.regulatory_ids
    assert "ley-29459" in reg.regulatory_ids

    dose = extract_literal_signals("¿Posología de diclofenaco dietilamina 11,6mg/g gel?")
    assert "11.6 mg/g" in dose.strength_phrases
    assert "diclofenaco" in dose.content_tokens
    assert "dietilamina" in dose.content_tokens


def test_reciprocal_rank_fusion_deduplicates_by_chunk_id_and_promotes_overlap():
    doc_diet = Document(
        id="chunk-diet",
        page_content="Diclofenaco dietilamina 11,6mg/g gel",
        metadata={"chunk_id": "chunk-diet", "filename": "DICLOFENACO_DIETILAMINA11_Gel.pdf"},
    )
    doc_sod = Document(
        id="chunk-sod",
        page_content="Diclofenaco sódico 10mg/g gel",
        metadata={"chunk_id": "chunk-sod", "filename": "DICLOFENACO_SODICO_Gel.pdf"},
    )
    doc_only_lex = Document(
        id="chunk-sod-p2",
        page_content="Dosis máxima diaria 16 g de diclofenaco sódico gel",
        metadata={"chunk_id": "chunk-sod-p2", "filename": "DICLOFENACO_SODICO_Gel.pdf"},
    )

    # Dense search ranked dietilamina #1 and sodico #2; lexical ranked sodico #1 and sodico p2 #2.
    fused = reciprocal_rank_fusion(
        vector_results=[(doc_diet, 0.21), (doc_sod, 0.26)],
        lexical_results=[(doc_sod, 0.85), (doc_only_lex, 0.62)],
        k=60,
        limit=10,
    )

    assert [c.chunk_id for c in fused] == ["chunk-sod", "chunk-diet", "chunk-sod-p2"]
    assert fused[0].vector_rank == 2
    assert fused[0].lexical_rank == 1
    assert fused[0].rrf_score == pytest.approx(1 / 62 + 1 / 61)


def test_reciprocal_rank_fusion_respects_candidate_budget():
    docs = [
        (Document(id=f"c-{i}", page_content=f"text {i}", metadata={"chunk_id": f"c-{i}"}), 0.1 + i * 0.01)
        for i in range(10)
    ]
    fused = reciprocal_rank_fusion(docs, [], k=60, limit=4)
    assert len(fused) == 4
    assert [c.chunk_id for c in fused] == ["c-0", "c-1", "c-2", "c-3"]


def test_bedrock_reranker_preserves_chunk_ids_and_records_cost():
    class FakeRerankClient:
        def __init__(self):
            self.calls = []

        def rerank(self, **kwargs):
            self.calls.append(kwargs)
            return {
                "results": [
                    {"index": 1, "relevanceScore": 0.91},
                    {"index": 0, "relevanceScore": 0.42},
                ]
            }

    docs = [
        Document(id="chunk-a", page_content="Dietilamina gel", metadata={"chunk_id": "chunk-a", "filename": "DIET.pdf", "page": 0}),
        Document(id="chunk-b", page_content="Sódico gel", metadata={"chunk_id": "chunk-b", "filename": "SODICO.pdf", "page": 0}),
        Document(id="chunk-c", page_content="Otro", metadata={"chunk_id": "chunk-c", "filename": "OTRO.pdf", "page": 1}),
    ]
    fake_client = FakeRerankClient()
    reranker = BedrockReranker(
        model_id="cohere.rerank-v3-5:0",
        region_name="us-east-1",
        shortlist_size=2,
        timeout_seconds=2.0,
        client=fake_client,
    )

    clock = StageClock()
    token = current_clock.set(clock)
    try:
        result = asyncio.run(reranker.rerank("diclofenaco sodico gel", docs, top_n=2))
    finally:
        current_clock.reset(token)

    assert result.used_fallback is False
    assert [stable_chunk_id(d) for d in result.documents] == ["chunk-b", "chunk-a"]
    assert result.scores == [pytest.approx(0.91), pytest.approx(0.42)]
    # Verify shortlist cap (only 2 docs sent, not 3).
    assert len(fake_client.calls[0]["sources"]) == 2
    assert "rerank" in clock.durations_ms
    assert len(clock.usages) == 1
    assert clock.usages[0].stage == "rerank"
    assert clock.usages[0].requests == 1
    assert estimate_cost_usd(clock.usages) == pytest.approx(0.002)


def test_bedrock_reranker_falls_back_to_fused_order_on_timeout():
    class SlowClient:
        def rerank(self, **kwargs):
            time.sleep(0.25)
            return {"results": [{"index": 1, "relevanceScore": 0.9}]}

    docs = [
        Document(id="chunk-1", page_content="First fused", metadata={"chunk_id": "chunk-1"}),
        Document(id="chunk-2", page_content="Second fused", metadata={"chunk_id": "chunk-2"}),
    ]
    reranker = BedrockReranker(
        model_id="cohere.rerank-v3-5:0",
        region_name="us-east-1",
        shortlist_size=5,
        timeout_seconds=0.05,
        client=SlowClient(),
    )

    result = asyncio.run(reranker.rerank("consulta", docs, top_n=2))

    assert result.used_fallback is True
    assert [stable_chunk_id(d) for d in result.documents] == ["chunk-1", "chunk-2"]
    assert reranker.total_calls == 1
    assert reranker.fallback_calls == 1
    assert reranker.fallback_rate == pytest.approx(1.0)


def test_hybrid_retriever_enforces_vector_distance_gate_and_refuses_out_of_domain():
    class StubRouter:
        async def route(self, question, history=""):
            return QueryRoute(search_query=question, medicines=[], intent="general")

    class StubVectorRetriever:
        async def retrieve_with_scores(self, queries):
            # All vector results exceed max_distance=0.7.
            return [(Document(id="far-1", page_content="irrelevante"), 0.85)]

        async def enrich_documents(self, documents):
            return documents

    class StubLexicalRetriever:
        async def retrieve_with_scores(self, queries):
            return []

    retriever = MultiqueryRetriever(
        vector_retriever=StubVectorRetriever(),
        lexical_retriever=StubLexicalRetriever(),
        query_router=StubRouter(),
        retrieval_mode="hybrid",
        max_distance=0.7,
        min_results=3,
        max_results=5,
        expansion_max_queries=0,
    )

    docs = asyncio.run(retriever.ainvoke("receta tradicional de ceviche peruano"))
    assert docs == []


def test_hybrid_rerank_retriever_fuses_and_reranks_end_to_end():
    class StubRouter:
        async def route(self, question, history=""):
            return QueryRoute(
                search_query="diclofenaco sodico 10 mg/g gel",
                medicines=["diclofenaco sódico"],
                intent="dosage",
            )

    doc_diet = Document(
        id="chunk-diet",
        page_content="Diclofenaco dietilamina 11,6mg/g",
        metadata={"chunk_id": "chunk-diet", "filename": "DICLOFENACO_DIETILAMINA11_Gel.pdf"},
    )
    doc_sod = Document(
        id="chunk-sod",
        page_content="Diclofenaco sódico 10mg/g gel posología",
        metadata={"chunk_id": "chunk-sod", "filename": "DICLOFENACO_SODICO_Gel.pdf"},
    )
    doc_sod_2 = Document(
        id="chunk-sod-2",
        page_content="Diclofenaco sódico dosis máxima 16 g al día",
        metadata={"chunk_id": "chunk-sod-2", "filename": "DICLOFENACO_SODICO_Gel.pdf"},
    )

    class StubVectorRetriever:
        async def retrieve_with_scores(self, queries):
            return [(doc_diet, 0.22), (doc_sod, 0.27), (doc_sod_2, 0.30)]

        async def enrich_documents(self, documents):
            return documents

    class StubLexicalRetriever:
        async def retrieve_with_scores(self, queries):
            return [(doc_sod_2, 0.9), (doc_sod, 0.8)]

    class StubReranker:
        def __init__(self):
            self.seen_ids = []

        async def rerank(self, query, documents, *, top_n):
            self.seen_ids = [stable_chunk_id(d) for d in documents]
            # Promote chunk-sod-2 to #1
            ordered = sorted(
                documents,
                key=lambda d: 0 if stable_chunk_id(d) == "chunk-sod-2" else 1,
            )[:top_n]
            from app.services.reranker import RerankResult

            return RerankResult(
                documents=ordered,
                scores=[0.95] * len(ordered),
                used_fallback=False,
                latency_ms=12.0,
            )

    reranker = StubReranker()
    retriever = MultiqueryRetriever(
        vector_retriever=StubVectorRetriever(),
        lexical_retriever=StubLexicalRetriever(),
        reranker=reranker,
        query_router=StubRouter(),
        retrieval_mode="hybrid_rerank",
        max_distance=0.7,
        min_results=3,
        max_results=2,
        expansion_max_queries=0,
    )

    docs = asyncio.run(retriever.ainvoke("dosis máxima de diclofenaco sódico gel"))
    assert [stable_chunk_id(d) for d in docs] == ["chunk-sod-2", "chunk-sod"]
    assert set(reranker.seen_ids) == {"chunk-diet", "chunk-sod", "chunk-sod-2"}


def test_vector_retriever_filters_out_unpublished_documents():
    class FakeStore:
        pass

    retriever = VectorRetriever(
        vector_store=FakeStore(),  # type: ignore[arg-type]
        collection="digemid",
        metadata_engine=object(),
        metadata_cache_ttl_seconds=300.0,
    )
    retriever._load_collection_metadata = lambda: {  # type: ignore[method-assign]
        "hash-published": {
            "id": 1,
            "doc_hash": "hash-published",
            "filename": "PUBLISHED.pdf",
            "source_url": None,
        }
    }

    pub_doc = Document(id="c1", page_content="ok", metadata={"doc_hash": "hash-published"})
    rev_doc = Document(id="c2", page_content="draft", metadata={"doc_hash": "hash-review"})
    arc_doc = Document(id="c3", page_content="old", metadata={"doc_hash": "hash-archived"})

    filtered = asyncio.run(
        retriever.filter_published([(pub_doc, 0.2), (rev_doc, 0.15), (arc_doc, 0.1)])
    )
    assert [doc.id for doc, _ in filtered] == ["c1"]


def test_estimate_cost_combines_token_and_rerank_request_usage():
    usages = [
        ModelUsage(
            stage="router",
            provider="bedrock",
            model="us.amazon.nova-micro-v1:0",
            input_tokens=500,
            output_tokens=40,
        ),
        ModelUsage(
            stage="rerank",
            provider="bedrock",
            model="cohere.rerank-v3-5:0",
            input_tokens=0,
            output_tokens=0,
            requests=1,
        ),
        ModelUsage(
            stage="answer",
            provider="bedrock",
            model="us.amazon.nova-lite-v1:0",
            input_tokens=2000,
            output_tokens=100,
        ),
    ]
    expected = (
        (500 * 0.035 + 40 * 0.14) / 1_000_000
        + 0.002
        + (2000 * 0.06 + 100 * 0.24) / 1_000_000
    )
    assert estimate_cost_usd(usages) == pytest.approx(expected)
