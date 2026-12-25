"""Unit tests for provenance-aware semantic cache and hard-negative guards (#11)."""

import asyncio

from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage

from app.schemas.chat_events import (
    Citation,
    CitationLocation,
    CitationSource,
    CitationsAvailable,
    TextDelta,
    TurnMetricsReported,
)
from app.services.chat import ChatService
from app.services.context_builder import ContextBuilder
from app.services.semantic_cache import (
    CacheLookupResult,
    extract_cache_guard_signature,
)


def test_guard_signature_blocks_hard_negative_collisions():
    # Different strength -> MUST have different guard_hash
    s_sod_10 = extract_cache_guard_signature("¿Cuál es la dosis máxima de diclofenaco sódico 10 mg/g gel?")
    s_diet_23 = extract_cache_guard_signature("¿Cuál es la dosis máxima de diclofenaco dietilamina 23.2 mg/g gel?")
    assert s_sod_10.guard_hash != s_diet_23.guard_hash

    sim_240 = extract_cache_guard_signature("¿Cuál es la dosis de simeticona 240 mg cápsula?")
    sim_40 = extract_cache_guard_signature("¿Cuál es la dosis de simeticona 40 mg tableta?")
    assert sim_240.guard_hash != sim_40.guard_hash

    # Different population -> MUST have different guard_hash
    ibu_adult = extract_cache_guard_signature("¿Cuál es la dosis de ibuprofeno 200 mg en adultos?")
    ibu_child = extract_cache_guard_signature("¿Cuál es la dosis de ibuprofeno 200 mg en niños?")
    assert ibu_adult.guard_hash != ibu_child.guard_hash

    # Different intent -> MUST have different guard_hash
    clot_ind = extract_cache_guard_signature("¿Para qué sirve el clotrimazol 1% crema?")
    clot_con = extract_cache_guard_signature("¿Cuáles son las contraindicaciones del clotrimazol 1% crema?")
    assert clot_ind.guard_hash != clot_con.guard_hash

    # Genuine paraphrase with identical product/strength/form/intent -> SAME guard_hash!
    p1 = extract_cache_guard_signature("¿Cuál es la dosis máxima diaria de diclofenaco sódico 10 mg/g gel?")
    p2 = extract_cache_guard_signature("Dime la dosis máxima diaria del gel diclofenaco sódico 10mg/g")
    assert p1.guard_hash == p2.guard_hash
    assert p1.exact_key != p2.exact_key


def test_chat_service_serves_exact_cache_hit_without_calling_retriever_or_llm():
    cached_citation = Citation(
        id="cit_1",
        label="S1",
        source=CitationSource(
            document_id="9",
            document_version="hash-v1",
            chunk_id="chunk-1",
            filename="DICLOFENACO_SODICO_Gel.pdf",
        ),
        location=CitationLocation(page=1, start_index=0, end_index=20),
        excerpt="La dosis máxima diaria es 16 g de gel.",
    )

    class FakeCache:
        async def lookup(self, question, *, history="", safety_level="normal"):
            return (
                CacheLookupResult(
                    status="exact_hit",
                    answer_text="La dosis máxima diaria es 16 g de gel [S1].",
                    citations=[cached_citation],
                    similarity=1.0,
                    collection_revision=3,
                    entry_id=42,
                ),
                None,
            )

        async def store(self, **kwargs):
            raise AssertionError("Should not store on cache hit")

    class FailingRetriever:
        async def ainvoke(self, query, *, history=""):
            raise AssertionError("Retriever must NOT run on cache hit")

    class FailingAnswerStreamer:
        async def stream(self, **kwargs):
            raise AssertionError("LLM must NOT run on cache hit")
            yield "unreachable"

    service = ChatService(
        document_retriever=FailingRetriever(),
        context_formatter=ContextBuilder(),
        answer_streamer=FailingAnswerStreamer(),
        answer_cache=FakeCache(),
    )

    events = asyncio.run(
        _collect(service.stream([HumanMessage(content="¿Dosis máxima diclofenaco sódico 10 mg/g gel?")]))
    )

    cits = [e for e in events if isinstance(e, CitationsAvailable)]
    deltas = [e.text for e in events if isinstance(e, TextDelta)]
    metrics = [e for e in events if isinstance(e, TurnMetricsReported)]

    assert len(cits) == 1
    assert cits[0].citations[0].source.document_version == "hash-v1"
    assert "".join(deltas) == "La dosis máxima diaria es 16 g de gel [S1]."
    assert metrics[0].cache_status == "exact_hit"
    assert metrics[0].estimated_cost_usd == 0.0


def test_chat_service_bypasses_cache_on_followup_history_and_populates_on_miss():
    stored_calls = []

    class FakeCache:
        async def lookup(self, question, *, history="", safety_level="normal"):
            if history:
                return CacheLookupResult(status="bypass"), None
            return CacheLookupResult(status="miss", collection_revision=5), [0.1, 0.2]

        async def store(self, **kwargs):
            stored_calls.append(kwargs)
            return True

    class FakeRetriever:
        async def ainvoke(self, query, *, history=""):
            return [
                Document(
                    id="c1",
                    page_content="Posología adultos: 16 g al día.",
                    metadata={"filename": "DICLOFENACO_SODICO_Gel.pdf", "document_version": "hash-v1", "page": 0},
                )
            ]

    class FakeAnswerStreamer:
        async def stream(self, **kwargs):
            yield "Dosis máxima 16 g [S1]."

    service = ChatService(
        document_retriever=FakeRetriever(),
        context_formatter=ContextBuilder(),
        answer_streamer=FakeAnswerStreamer(),
        answer_cache=FakeCache(),
    )

    # 1. Standalone miss -> stores with expected_revision=5
    events_miss = asyncio.run(
        _collect(service.stream([HumanMessage(content="¿Dosis máxima diclofenaco sódico?")]))
    )
    assert len(stored_calls) == 1
    assert stored_calls[0]["expected_revision"] == 5
    metrics_miss = [e for e in events_miss if isinstance(e, TurnMetricsReported)][0]
    assert metrics_miss.cache_status == "miss"

    # 2. Multi-turn follow-up -> bypasses cache (does NOT store)
    events_followup = asyncio.run(
        _collect(
            service.stream(
                [
                    HumanMessage(content="¿Para qué sirve paracetamol?"),
                    AIMessage(content="Para dolor y fiebre."),
                    HumanMessage(content="¿Y cuál es la dosis máxima?"),
                ]
            )
        )
    )
    assert len(stored_calls) == 1
    metrics_followup = [e for e in events_followup if isinstance(e, TurnMetricsReported)][0]
    assert metrics_followup.cache_status == "bypass"


def test_evict_by_question_removes_flagged_cache_entry():
    from sqlalchemy import create_engine, text
    from app.services.semantic_cache import SemanticAnswerCache

    db_engine = create_engine("sqlite:///:memory:")
    with db_engine.begin() as conn:
        conn.execute(text("ATTACH DATABASE ':memory:' AS rag"))
        conn.execute(
            text(
                """
                CREATE TABLE rag.answer_cache (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    collection TEXT NOT NULL,
                    pipeline_version TEXT NOT NULL,
                    collection_revision INTEGER NOT NULL,
                    exact_key TEXT NOT NULL
                )
                """
            )
        )
        sig = extract_cache_guard_signature(
            "¿Dosis máxima de diclofenaco sódico 10 mg/g gel?",
            collection="digemid",
            pipeline_version="pv-1",
        )
        conn.execute(
            text(
                "INSERT INTO rag.answer_cache (collection, pipeline_version, collection_revision, exact_key) "
                "VALUES ('digemid', 'pv-1', 1, :k)"
            ),
            {"k": sig.exact_key},
        )

    cache = SemanticAnswerCache(
        db_engine=db_engine,
        collection="digemid",
        pipeline_version="pv-1",
        enabled=True,
    )
    lookup, _ = asyncio.run(cache.lookup("¿Y la dosis máxima?", history="Usuario: x"))
    assert lookup.status == "bypass"
    assert cache.evict_by_question("¿Dosis máxima de diclofenaco sódico 10 mg/g gel?") == 1
    assert cache.evict_by_question("¿Dosis máxima de diclofenaco sódico 10 mg/g gel?") == 0


async def _collect(stream):
    return [chunk async for chunk in stream]
