"""Unit tests for side-by-side medicine comparison parsing, attribution validation, and SSE streaming (#6)."""

from __future__ import annotations

import asyncio
import json

from langchain_core.messages import HumanMessage
import pytest

from app.adapters.vercel_ai_stream import VercelAIStream
from app.schemas.chat_events import (
    Citation,
    CitationLocation,
    CitationSource,
    ComparedProduct,
    ComparisonCell,
    ComparisonReady,
    ComparisonRow,
)
from app.services.chat import ChatService
from app.services.medicine_comparison import (
    ComparisonResult,
    MedicineComparisonService,
    _match_published_documents,
    parse_comparison_request,
    validate_comparison_attribution,
)


CIT_LEFT = Citation(
    id="S1:hash-left:1",
    label="S1",
    source=CitationSource(
        document_id="19",
        document_version="hash-left",
        chunk_id="c1",
        filename="PARACETAMOL500_Tableta.pdf",
        url=None,
    ),
    location=CitationLocation(page=1, page_label="1", start_index=0, end_index=20),
    excerpt="Paracetamol 500 mg.",
)
LEFT_PRODUCT = ComparedProduct(
    query="paracetamol",
    display_name="Paracetamol 500 mg Tableta",
    doc_hash="hash-left",
    filename="PARACETAMOL500_Tableta.pdf",
    source_mode="medicine_card",
)


@pytest.mark.parametrize(
    ("context", "expected"),
    [
        ("para lactantes", "pediatrico"),
        ("para 12 kg", "pediatrico"),
        ("para un niño de 15 kg", "pediatrico"),
        ("para un adulto de 70 kg", "adultos"),
        ("en gotas para adultos", "adultos"),
        ("si estoy amamantando", "embarazo"),
        ("para gestantes", "embarazo"),
        ("para adolescentes", "adultos"),
        ("en suspensión", "pediatrico"),
        ("en suspension", "pediatrico"),
        ("en suspensión para adultos", "adultos"),
        ("", "general"),
    ],
)
def test_comparison_population_focus(context, expected):
    request = parse_comparison_request(f"Compara paracetamol vs ibuprofeno {context}")
    assert request is not None
    assert request.population_focus == expected


def test_parse_comparison_request_handles_vs_entre_and_positional_followups():
    p1 = parse_comparison_request(
        "Compara paracetamol 500 mg tableta vs ibuprofeno 200 mg tableta recubierta"
    )
    assert p1 is not None
    assert "paracetamol 500 mg tableta" in p1.left_query.lower()
    assert "ibuprofeno 200 mg tableta recubierta" in p1.right_query.lower()

    # Spanish "e" before "ibuprofeno"
    p2 = parse_comparison_request(
        "¿Cuál es la diferencia entre diclofenaco sódico gel e ibuprofeno gel?"
    )
    assert p2 is not None
    assert "diclofenaco" in p2.left_query.lower()
    assert "ibuprofeno gel" in p2.right_query.lower()

    # Positional follow-up referring to "el primero y el segundo"
    history = (
        "Usuario: Compara paracetamol 500 mg tableta vs ibuprofeno 200 mg tableta recubierta\n"
        "Asistente: Comparación verificada: **Paracetamol 500 mg Tableta** vs **Ibuprofeno 200 mg Tableta Recubierta**."
    )
    p3 = parse_comparison_request(
        "¿Y cuál es la diferencia entre el primero y el segundo en el embarazo?",
        history=history,
    )
    assert p3 is not None
    assert p3.left_query == "Paracetamol 500 mg Tableta"
    assert p3.right_query == "Ibuprofeno 200 mg Tableta Recubierta"
    assert p3.population_focus == "embarazo"

    # Positional substitution with a new third medicine
    p4 = parse_comparison_request(
        "Compara el primero con diclofenaco sódico gel",
        history=history,
    )
    assert p4 is not None
    assert p4.left_query == "Paracetamol 500 mg Tableta"
    assert "diclofenaco" in p4.right_query.lower()


def test_match_published_documents_isolates_combos_and_abstains_on_missing():
    docs = [
        {"id": 16, "doc_hash": "h-nap", "filename": "NAPROXENO_TabletaRecubierta.pdf", "source_url": None},
        {"id": 19, "doc_hash": "h-par", "filename": "PARACETAMOL500_Tableta.pdf", "source_url": None},
        {"id": 27, "doc_hash": "h-caf", "filename": "PARACETAMOL500_CAFEINA65_TABLETA.pdf", "source_url": None},
        {"id": 49, "doc_hash": "h-ds", "filename": "DS-020-2024-SA.pdf", "source_url": None},
    ]

    nap = _match_published_documents("naproxeno tableta recubierta", docs)
    assert [d["id"] for d in nap] == [16]

    # Single-ingredient paracetamol excludes combination PDF.
    para = _match_published_documents("paracetamol 500 mg tableta", docs)
    assert [d["id"] for d in para] == [19]

    # Prescription drug absent from DIGEMID OTC corpus returns empty (clean abstention).
    missing = _match_published_documents("amoxicilina 500 mg", docs)
    assert missing == []


def test_validate_comparison_attribution_catches_cross_product_misattribution():
    cit_right = Citation(
        id="S2:hash-right:2",
        label="S2",
        source=CitationSource(
            document_id="12",
            document_version="hash-right",
            chunk_id="c2",
            filename="IBUPROFENO_TabletaRecubierta.pdf",
            url=None,
        ),
        location=CitationLocation(page=2, page_label="2", start_index=0, end_index=20),
        excerpt="Ibuprofeno 200 mg.",
    )
    comp = ComparisonReady(
        left=LEFT_PRODUCT,
        right=ComparedProduct(
            query="ibuprofeno",
            display_name="Ibuprofeno 200 mg Tableta Recubierta",
            doc_hash="hash-right",
            filename="IBUPROFENO_TabletaRecubierta.pdf",
            source_mode="medicine_card",
        ),
        rows=[
            ComparisonRow(
                field_key="max_daily_dose",
                label="Dosis máxima diaria",
                left=ComparisonCell(status="cited", value="3 g/día", citation_label="S1", source_page=1),
                # Intentionally mismatched citation S1 (left doc) placed in right column!
                right=ComparisonCell(status="cited", value="1200 mg/día", citation_label="S1", source_page=1),
            )
        ],
    )

    validated, _, violations = validate_comparison_attribution(comp, [CIT_LEFT, cit_right])
    assert violations == 1
    assert validated.rows[0].left.status == "cited"
    assert validated.rows[0].right.status == "unavailable"
    assert "no corresponder" in (validated.rows[0].right.reason or "").lower()


def test_chat_service_and_vercel_stream_emit_data_comparison_event():
    class FakeComparison:
        async def compare_from_question(self, question: str, *, history: str = "", safety_level: str = "normal"):
            comp = ComparisonReady(
                left=LEFT_PRODUCT.model_copy(update={"query": "paracetamol 500 mg"}),
                right=ComparedProduct(
                    query="amoxicilina",
                    display_name="amoxicilina",
                    source_mode="unresolved",
                ),
                rows=[
                    ComparisonRow(
                        field_key="active_ingredient",
                        label="Principio activo",
                        left=ComparisonCell(status="cited", value="paracetamol", citation_label="S1", source_page=1),
                        right=ComparisonCell(status="unavailable", reason="Producto no encontrado en DIGEMID."),
                    )
                ],
            )
            return ComparisonResult(
                comparison=comp,
                citations=[CIT_LEFT],
                summary_markdown="Comparación verificada: **Paracetamol 500 mg Tableta** vs **amoxicilina**.",
            )

    class DummyRetriever:
        async def ainvoke(self, query: str, *, history: str = ""):
            raise AssertionError("Retriever should not be called on comparison hit")

    class DummyFormatter:
        def build(self, documents):
            return ""

    class DummyStreamer:
        async def stream(self, **kwargs):
            yield ""

    chat = ChatService(
        document_retriever=DummyRetriever(),
        context_formatter=DummyFormatter(),
        answer_streamer=DummyStreamer(),
        medicine_comparison=FakeComparison(),
    )

    async def _collect():
        events = chat.stream([HumanMessage(content="Compara paracetamol 500 mg vs amoxicilina")])
        return [chunk async for chunk in VercelAIStream(events).stream()]

    raw_chunks = asyncio.run(_collect())
    payloads = [
        json.loads(line[len("data: ") :])
        for line in raw_chunks
        if line.startswith("data: {")
    ]
    types = [p["type"] for p in payloads]
    assert "data-comparison" in types
    assert "data-citation" in types
    assert "data-metrics" in types
    metrics_payload = [p["data"] for p in payloads if p["type"] == "data-metrics"][-1]
    assert metrics_payload["answer_source"] == "comparison"


def test_match_published_documents_does_not_match_strength_inside_another():
    docs = [
        {"id": 1, "doc_hash": "h40", "filename": "SIMETICONA40_TABLETA.pdf", "source_url": None},
        {"id": 2, "doc_hash": "h240", "filename": "SIMETICONA 240 mg CAPSULA.pdf", "source_url": None},
    ]
    assert [d["id"] for d in _match_published_documents("simeticona 40 mg", docs)] == [1]


def test_get_structured_model_initializes_and_caches_structured_output():
    calls: list[tuple[type, dict]] = []
    sentinel = object()

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            calls.append((schema, kwargs))
            return sentinel

    service = MedicineComparisonService(
        db_engine=None,  # type: ignore[arg-type]
        card_store=None,  # type: ignore[arg-type]
        model=FakeModel(),
    )

    first = service._get_structured_model()
    second = service._get_structured_model()

    assert first is sentinel
    assert second is sentinel
    assert len(calls) == 1
    assert calls[0][1]["include_raw"] is True
