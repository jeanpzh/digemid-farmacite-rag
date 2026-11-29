"""Unit tests for the read-only DIGEMID MCP server contract, bounds, quotas, and log redaction (#9)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.documents import Document

from app import mcp_server
from app.dependencies import chat
from app.mcp_server import build_mcp_server
from app.services.lexical_retriever import LexicalRetriever
from app.services.mcp_service import (
    HANDLING_NOTICE,
    MAX_EXCERPT_CHARS,
    MAX_LIMIT,
    MAX_QUERY_CHARS,
    MAX_RESPONSE_BYTES,
    ClientQuotaLimiter,
    DigemidMcpService,
    redact_query_for_log,
)
from app.services.query_router import QueryRoute
from app.services.vector_retriever import VectorRetriever


def _fake_docs(n: int = 10) -> list[Document]:
    return [
        Document(
            page_content=f"Fragmento oficial DIGEMID #{i}: " + ("texto clínico verificado " * 30),
            metadata={
                "document_id": str(10 + i),
                "doc_hash": f"hash-{i}",
                "chunk_id": f"chunk-{i}",
                "filename": f"MEDICAMENTO_{i}.pdf",
                "page": i,
                "page_label": str(i + 1),
                "start_index": 0,
            },
        )
        for i in range(n)
    ]


def test_redact_query_for_log_never_exposes_raw_query_text():
    raw = "Mi DNI es 12345678, ¿puedo tomar paracetamol 500 mg?"
    meta = redact_query_for_log(raw)
    assert "12345678" not in str(meta)
    assert "paracetamol" not in str(meta)
    assert meta["query_len"] == len(raw)
    assert len(meta["query_sha256_12"]) == 12


def test_quota_limiter_enforces_per_client_sliding_window():
    limiter = ClientQuotaLimiter(max_requests=2, window_seconds=60.0)
    assert limiter.allow("client-a", now=100.0)[0] is True
    assert limiter.allow("client-a", now=110.0)[0] is True
    allowed, retry_after = limiter.allow("client-a", now=120.0)
    assert allowed is False
    assert retry_after == 40.0
    # Other clients remain unaffected.
    assert limiter.allow("client-b", now=120.0)[0] is True
    # After window expires, client-a is allowed again.
    assert limiter.allow("client-a", now=161.0)[0] is True


def test_search_digemid_enforces_input_bounds_result_caps_timeouts_and_untrusted_notice():
    class FakeRetriever:
        def __init__(self, mode: str = "ok"):
            self.mode = mode

        async def ainvoke(self, query: str, *, history: str = "") -> list[Document]:
            if self.mode == "empty":
                return []
            if self.mode == "slow":
                await asyncio.sleep(0.2)
                return _fake_docs(1)
            return _fake_docs(12)

    svc = DigemidMcpService(
        retriever=FakeRetriever("ok"),
        db_engine=MagicMock(),
        card_store=MagicMock(),
        quota_per_minute=5,
    )

    # 1. Empty & oversized queries fail with structured invalid_input.
    empty_res = asyncio.run(svc.search_digemid("   "))
    assert empty_res.status == "invalid_input"
    huge_res = asyncio.run(svc.search_digemid("a" * (MAX_QUERY_CHARS + 1)))
    assert huge_res.status == "invalid_input"

    # 2. Valid query caps results <= MAX_LIMIT, excerpts <= MAX_EXCERPT_CHARS, payload <= MAX_RESPONSE_BYTES.
    ok_res = asyncio.run(svc.search_digemid("paracetamol 500 mg", limit=99))
    assert ok_res.status == "ok"
    assert ok_res.content_type == "quoted_source_material_only"
    assert ok_res.handling_notice == HANDLING_NOTICE
    assert 1 <= ok_res.total_returned <= MAX_LIMIT
    assert all(len(p.excerpt) <= MAX_EXCERPT_CHARS for p in ok_res.results)
    assert ok_res.payload_bytes <= MAX_RESPONSE_BYTES

    # 3. No-results returns structured no_results contract.
    empty_svc = DigemidMcpService(
        retriever=FakeRetriever("empty"),
        db_engine=MagicMock(),
        card_store=MagicMock(),
    )
    no_res = asyncio.run(empty_svc.search_digemid("receta de ceviche"))
    assert no_res.status == "no_results"
    assert no_res.results == []

    # 4. Timeout returns structured timeout contract.
    slow_svc = DigemidMcpService(
        retriever=FakeRetriever("slow"),
        db_engine=MagicMock(),
        card_store=MagicMock(),
        timeout_seconds=0.05,
    )
    to_res = asyncio.run(slow_svc.search_digemid("paracetamol"))
    assert to_res.status == "timeout"

    # 5. Quota exceeded after budget exhausted.
    quota_svc = DigemidMcpService(
        retriever=FakeRetriever("ok"),
        db_engine=MagicMock(),
        card_store=MagicMock(),
        quota_per_minute=1,
    )
    assert asyncio.run(quota_svc.search_digemid("paracetamol", client_id="burst")).status == "ok"
    q_res = asyncio.run(quota_svc.search_digemid("paracetamol", client_id="burst"))
    assert q_res.status == "quota_exceeded"
    assert (q_res.retry_after_seconds or 0) > 0


def test_build_mcp_server_registers_three_read_only_tools():
    svc = DigemidMcpService(
        retriever=MagicMock(),
        db_engine=MagicMock(),
        card_store=MagicMock(),
    )
    server = build_mcp_server(service=svc)
    tools = asyncio.run(server.list_tools())
    by_name = {t.name: t for t in tools}
    assert set(by_name.keys()) == {
        "search_digemid",
        "get_medicine_card",
        "list_published_sources",
    }
    for tool in by_name.values():
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False


@pytest.mark.parametrize("mode", ["direct", "routed"])
def test_default_mcp_service_uses_configured_query_routing(monkeypatch, mode):
    query = "dosis máxima de paracetamol"
    rewritten = "paracetamol posología"
    expansion = "paracetamol dosis diaria"
    route = AsyncMock(return_value=QueryRoute(search_query=rewritten, medicines=[], intent="dosage"))
    generate = AsyncMock(return_value=[expansion])
    router_model = MagicMock()
    monkeypatch.setattr(chat, "QueryRouter", lambda **kwargs: SimpleNamespace(route=route))
    monkeypatch.setattr(chat, "QueryGenerator", lambda **kwargs: SimpleNamespace(generate_queries=generate))
    monkeypatch.setattr(mcp_server, "create_router_model", router_model)
    monkeypatch.setattr(mcp_server, "settings", SimpleNamespace(
        mcp_query_routing=mode,
        retrieval_mode="hybrid_rerank",
        vector_collection=chat.settings.vector_collection,
        medicine_cards_enabled=False,
    ))
    monkeypatch.setattr(mcp_server, "engine", object)
    monkeypatch.setattr(mcp_server, "vector_engine", object)
    monkeypatch.setattr(mcp_server, "create_embedding_service", object)

    first, overlap, distant, unpublished = _fake_docs(4)
    for doc in (first, overlap, distant, unpublished):
        doc.metadata.pop("filename")
        doc.metadata.pop("document_id")
    embeddings = AsyncMock(return_value=[[0.1]])
    search = AsyncMock(return_value=[
        (unpublished, 0.05), (first, 0.1), (overlap, 0.2), (distant, 0.95),
    ])
    store = SimpleNamespace(
        embeddings=SimpleNamespace(aembed_documents=embeddings),
        asimilarity_search_with_score_by_vector=search,
    )
    monkeypatch.setattr(mcp_server, "create_vector_store", lambda **kwargs: store)
    metadata = {
        f"hash-{i}": {
            "id": i + 10,
            "doc_hash": f"hash-{i}",
            "filename": f"MEDICAMENTO_{i}.pdf",
            "source_url": f"https://example.test/{i}.pdf",
        }
        for i in range(3)
    }
    monkeypatch.setattr(VectorRetriever, "_load_collection_metadata", lambda self: metadata)
    lexical = AsyncMock(return_value=[(overlap, 1.0)])
    monkeypatch.setattr(LexicalRetriever, "retrieve_with_scores", lexical)

    async def rerank(_query, shortlist, *, top_n):
        assert top_n == 1
        assert shortlist == [overlap, first]
        return SimpleNamespace(documents=[first])

    rerank_mock = AsyncMock(side_effect=rerank)
    monkeypatch.setattr(chat, "BedrockReranker", lambda **kwargs: SimpleNamespace(rerank=rerank_mock))
    # Force routed expansion and a one-document return limit in both modes.
    monkeypatch.setattr(chat, "settings", chat.settings.model_copy(update={"retrieval_max_results": 1}))
    response = asyncio.run(mcp_server.create_default_mcp_service().search_digemid(query))
    assert response.status == "ok"
    assert response.total_returned == 1
    passage = response.results[0]
    assert (passage.filename, passage.document_id, passage.document_version, passage.page, passage.url) == (
        "MEDICAMENTO_0.pdf", "10", "hash-0", 1, "https://example.test/0.pdf",
    )
    if mode == "direct":
        router_model.assert_not_called()
        route.assert_not_awaited()
        generate.assert_not_awaited()
        embeddings.assert_awaited_once_with([query])
        lexical.assert_awaited_once_with([query])
        search.assert_awaited_once()
        assert rerank_mock.await_args.args[0] == query
    else:
        router_model.assert_called_once_with()
        route.assert_awaited_once_with(query, history="")
        generate.assert_awaited_once_with(rewritten, history="")
        assert [call.args[0] for call in embeddings.await_args_list] == [[rewritten], [expansion]]
        assert rerank_mock.await_args.args[0] == rewritten
    assert search.await_args.kwargs["filter"] == {"collection": chat.settings.vector_collection}


def test_chat_retrieval_still_routes_with_history_when_mcp_is_direct(monkeypatch):
    monkeypatch.setattr(chat, "settings", chat.settings.model_copy(update={"mcp_query_routing": "direct"}))
    route = AsyncMock(return_value=QueryRoute(search_query="consulta reescrita", medicines=[], intent="general"))
    router = MagicMock(return_value=SimpleNamespace(route=route))
    generator = AsyncMock(return_value=["consulta expandida"])
    monkeypatch.setattr(chat, "QueryRouter", router)
    monkeypatch.setattr(chat, "QueryGenerator", lambda **kwargs: SimpleNamespace(generate_queries=generator))
    retrieve = AsyncMock(return_value=[])
    monkeypatch.setattr(VectorRetriever, "retrieve_with_scores", retrieve)
    router_model = object()
    service = chat.create_chat_service(model=object(), router_model=router_model, vector_store=object())

    asyncio.run(service._document_retriever.ainvoke("¿y la dosis?", history="paracetamol"))

    router.assert_called_once_with(model=router_model)
    route.assert_awaited_once_with("¿y la dosis?", history="paracetamol")
    generator.assert_awaited_once_with("consulta reescrita", history="paracetamol")
    assert [call.args[0] for call in retrieve.await_args_list] == [["consulta reescrita"], ["consulta expandida"]]
