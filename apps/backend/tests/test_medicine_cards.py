"""Unit tests for structured per-medicine cards resolution, grounding, and ChatService fast-path (#5)."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage
import pytest

from app.schemas.chat_events import (
    Citation,
    CitationsAvailable,
    SafetyTriageApplied,
    TextDelta,
    TurnMetricsReported,
)
from app.services.chat import ChatService
from app.services.medicine_card_extractor import (
    ExtractedFieldCandidate,
    _anchor_field_to_chunk,
    is_value_in_document,
)
from app.services.medicine_card_store import (
    MedicineCardLookupResult,
    MedicineCardStore,
    _resolve_matching_cards,
    contains_strength,
    detect_allowlist_intent,
    format_value_with_unit,
    normalize_formulation,
)
from app.services.safety_triage import SafetyTriageService


def _sample_cards() -> list[dict[str, Any]]:
    return [
        {
            "id": 1,
            "document_id": 19,
            "doc_hash": "hash-para-500",
            "filename": "PARACETAMOL500_Tableta.pdf",
            "product_key": "paracetamol-500-mg-tableta",
            "display_name": "Paracetamol 500 mg Tableta",
            "active_ingredient": "paracetamol",
            "secondary_ingredients": [],
            "formulation": "tableta",
            "strength": "500 mg",
            "is_combination": False,
            "source_url": None,
        },
        {
            "id": 2,
            "document_id": 20,
            "doc_hash": "hash-para-100",
            "filename": "PARACETAMOL100_SolucionOral.pdf",
            "product_key": "paracetamol-100-mg-ml-solucion-oral",
            "display_name": "Paracetamol 100 mg/ml Solución oral",
            "active_ingredient": "paracetamol",
            "secondary_ingredients": [],
            "formulation": "solucion oral",
            "strength": "100 mg/ml",
            "is_combination": False,
            "source_url": None,
        },
        {
            "id": 3,
            "document_id": 27,
            "doc_hash": "hash-para-caf",
            "filename": "PARACETAMOL500_CAFEINA65_TABLETA.pdf",
            "product_key": "paracetamol-500-mg-cafeina-65-mg-tableta",
            "display_name": "Paracetamol 500 mg + Cafeína 65 mg Tableta",
            "active_ingredient": "paracetamol",
            "secondary_ingredients": ["cafeina"],
            "formulation": "tableta",
            "strength": "500 mg / 65 mg",
            "is_combination": True,
            "source_url": None,
        },
        {
            "id": 4,
            "document_id": 44,
            "doc_hash": "hash-dimen-50",
            "filename": "Dimenhidrinato 50mg Tableta.pdf",
            "product_key": "dimenhidrinato-50-mg-tableta",
            "display_name": "Dimenhidrinato 50 mg Tableta",
            "active_ingredient": "dimenhidrinato",
            "secondary_ingredients": [],
            "formulation": "tableta",
            "strength": "50 mg",
            "is_combination": False,
            "source_url": None,
        },
    ]


@pytest.mark.parametrize("status", ["candidate", "missing", "conflicting", "reviewed"])
def test_extraction_cannot_grant_human_review(status, monkeypatch):
    engine = MagicMock()
    conn = engine.begin.return_value.__enter__.return_value
    conn.execute.return_value.scalar_one.return_value = 1
    store = MedicineCardStore(engine)
    monkeypatch.setattr(store, "get_card", lambda card_id: {"id": card_id})
    card = _sample_cards()[0].copy()
    for key in ("id", "product_key", "source_url"):
        card.pop(key)
    field = {
        "field_type": "active_ingredient",
        "status": status,
        "reviewer_note": "approved",
        "reviewed_by": "model",
        "reviewed_at": "2026-01-01",
    }

    if status == "reviewed":
        with pytest.raises(ValueError, match="revisión manual"):
            store.upsert_extracted_card(**card, extractor_version="test", fields=[field])
        assert not any("INSERT INTO rag.medicine_card_fields" in str(call.args[0])
                       for call in conn.execute.call_args_list)
        return

    store.upsert_extracted_card(**card, extractor_version="test", fields=[field])
    statement, params = conn.execute.call_args.args
    assert "INSERT INTO rag.medicine_card_fields" in str(statement)
    assert params["status"] == status
    assert not {"reviewer_note", "reviewed_by", "reviewed_at"} & params.keys()


def test_detect_allowlist_intent_accepts_single_factual_intents_and_rejects_comparisons():
    assert detect_allowlist_intent("¿Cuál es el principio activo de Dimenhidrinato 50 mg?") == "active_ingredient"
    assert detect_allowlist_intent("¿Se puede usar paracetamol 500 mg en el embarazo?") == "pregnancy"
    # Multi-intent or comparison queries must fall back to ordinary RAG.
    assert detect_allowlist_intent("Compara la dosis máxima de paracetamol e ibuprofeno") is None
    assert detect_allowlist_intent("¿Cuáles son las contraindicaciones y dosis máxima de paracetamol?") is None
    assert detect_allowlist_intent("¿Qué efectos adversos causa el ambroxol?") is None


@pytest.mark.parametrize(
    "question",
    [
        "¿Cuál es la posología y la dosis máxima diaria del diclofenaco sódico en gel?",
        "¿Cada cuántas horas se toma el paracetamol 500 mg y cuál es la dosis máxima?",
        "¿Cómo se aplica el diclofenaco gel y cuál es su dosis máxima diaria?",
        "¿Para qué sirve el naproxeno y cuáles son sus contraindicaciones?",
    ],
)
def test_questions_a_single_card_field_cannot_answer_go_to_rag(question):
    assert detect_allowlist_intent(question) is None


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("¿Cuál es la dosis máxima diaria del diclofenaco sódico en gel?", "max_daily_dose"),
        ("¿Cuáles son las contraindicaciones del ibuprofeno 200 mg?", "contraindications"),
        ("¿Quién no debe tomar naproxeno?", "contraindications"),
        ("¿Puedo usar paracetamol durante el embarazo?", "pregnancy"),
    ],
)
def test_single_field_questions_still_use_the_card(question, intent):
    assert detect_allowlist_intent(question) == intent


def test_entity_resolution_isolates_presentations_and_combinations():
    cards = _sample_cards()

    # Exact presentation resolves cleanly and excludes combination products.
    matches = _resolve_matching_cards(
        "¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta?",
        cards,
    )
    assert [c["id"] for c in matches] == [1]

    # Combination query matches combination card specifically.
    combo = _resolve_matching_cards(
        "¿Cuál es la dosis máxima diaria de paracetamol 500 mg con cafeína?",
        cards,
    )
    assert [c["id"] for c in combo] == [3]

    # Unspecified strength/form with multiple presentations returns ambiguous list (never picks randomly).
    ambiguous = _resolve_matching_cards(
        "¿Cuál es la dosis máxima diaria de paracetamol?",
        cards,
    )
    assert {c["id"] for c in ambiguous} == {1, 2}

    # Unreviewed strength (1000 mg) returns no match so chat falls back to RAG instead of leaking 500 mg.
    wrong_strength = _resolve_matching_cards(
        "¿Cuál es la dosis máxima diaria de paracetamol 1000 mg tableta?",
        cards,
    )
    assert wrong_strength == []

    # Single-presentation medicine resolves even without stating strength/form.
    single = _resolve_matching_cards(
        "¿Cuál es el principio activo del dimenhidrinato?",
        cards,
    )
    assert [c["id"] for c in single] == [4]


def _field(field_type: str, population: str, value: str, unit: str = "") -> dict[str, Any]:
    return {
        "id": 10,
        "field_type": field_type,
        "population": population,
        "value_text": value,
        "unit": unit,
        "qualifier": None,
        "source_document_id": 19,
        "source_doc_hash": "hash",
        "source_filename": "PARACETAMOL500_Tableta.pdf",
        "source_page": 2,
        "source_chunk_id": "chunk-2",
        "source_excerpt": "Texto del inserto.",
    }


def _store(cards: list[dict[str, Any]], fields: list[dict[str, Any]]) -> MedicineCardStore:
    engine = MagicMock()
    execute = engine.connect.return_value.__enter__.return_value.execute
    execute.side_effect = lambda _sql, params: MagicMock(
        mappings=lambda: MagicMock(all=lambda: [f for f in fields if f["field_type"] == params["field_type"]])
    )
    store = MedicineCardStore(db_engine=engine, collection="digemid", enabled=True)
    store._load_live_reviewed_cards = lambda: cards  # type: ignore[method-assign]
    return store


def test_pediatric_population_never_receives_adult_max_dose():
    store = _store([_sample_cards()[0]], [_field("max_daily_dose", "adultos", "4 g (4000 mg)", "mg/día")])

    child = store.lookup_for_chat("¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta para niños?")
    assert child.status == "missing_field"

    adult = store.lookup_for_chat("¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta en adultos?")
    assert adult.status == "hit"
    assert "4 g" in (adult.answer_text or "")
    assert adult.citations[0].location.page == 2


@pytest.mark.parametrize(
    "detail",
    [
        "para mi hijo de 8 años",
        "para un niño de 10 kg",
        "en adultos con insuficiencia hepática",
        "si tomo alcohol",
        "en adultos mayores",
        "con clorfenamina",
        "con ibuprofeno",
    ],
)
def test_a_detail_the_card_does_not_explain_goes_to_rag(detail):
    store = _store([_sample_cards()[0]], [_field("max_daily_dose", "adultos", "4 g")])
    result = store.lookup_for_chat(f"¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta {detail}?")
    assert result.status == "not_eligible"


def test_pregnancy_advice_is_not_reused_for_breastfeeding():
    store = _store([_sample_cards()[0]], [_field("pregnancy", "embarazo", "Usar la dosis mínima eficaz.")])
    assert store.lookup_for_chat("¿Puedo tomar paracetamol 500 mg en el embarazo?").status == "hit"
    assert store.lookup_for_chat("¿Puedo tomar paracetamol 500 mg durante la lactancia?").status == "missing_field"


def _card(name: str, strength: str, formulation: str) -> dict[str, Any]:
    return {
        **_sample_cards()[0],
        "display_name": f"{name} {strength} {formulation}",
        "active_ingredient": name,
        "strength": strength,
        "formulation": normalize_formulation(formulation),
    }


@pytest.mark.parametrize(
    ("question", "card"),
    [
        ("dosis máxima de ácido mefenámico", _card("ácido acetilsalicílico", "500 mg", "tableta")),
        ("dosis máxima de simeticona 40 mg", _card("simeticona", "240 mg", "cápsula blanda")),
        ("contraindicaciones de clotrimazol 2% crema", _card("clotrimazol", "1%", "crema")),
        ("dosis máxima de diclofenaco dietilamina gel", _card("diclofenaco sódico", "10 mg/g", "gel")),
        ("dosis máxima de paracetamol", _sample_cards()[2]),
    ],
)
def test_a_card_for_another_product_never_matches(question, card):
    assert _resolve_matching_cards(question, [card]) == []


def test_salt_name_is_optional():
    card = _card("diclofenaco sódico", "10 mg/g", "gel")
    assert _resolve_matching_cards("dosis máxima de diclofenaco gel", [card]) == [card]


def test_strength_formulation_and_units_keep_their_meaning():
    assert contains_strength("Simeticona 240 mg", "40mg") is False
    assert contains_strength("Simeticona 40 mg", "40mg") is True
    assert normalize_formulation("Solución tópica") == "solucion topica"
    assert normalize_formulation("Polvo para solución oral") == "polvo"
    assert format_value_with_unit("60 mg", "mg/kg/día") == "60 mg/kg/día"
    assert format_value_with_unit("4 g (4000 mg)", "mg/día") == "4 g (4000 mg)"


def test_chat_service_serves_card_fast_path_and_keeps_safety_triage_first():
    retriever_called = False

    class FakeRetriever:
        async def ainvoke(self, query: str, *, history: str = "") -> list[Document]:
            nonlocal retriever_called
            retriever_called = True
            return []

    class FakeFormatter:
        def build(self, documents: list[Document]) -> str:
            return ""

    class FakeStreamer:
        async def stream(self, *, question: str, history: str, sources: str):
            yield "from-llm"

    fake_store = MagicMock()
    fake_store.lookup_for_chat.return_value = MedicineCardLookupResult(
        status="hit",
        intent="max_daily_dose",
        card_id=1,
        field_id=10,
        display_name="Paracetamol 500 mg Tableta",
        answer_text="**Paracetamol 500 mg Tableta — Dosis máxima diaria (adultos):**\n4 g/día [S1]",
        citations=[
            Citation.model_validate(
                {
                    "id": "S1:hash-para-500:2",
                    "label": "S1",
                    "source": {
                        "document_id": "19",
                        "document_version": "hash-para-500",
                        "chunk_id": "c-2",
                        "filename": "PARACETAMOL500_Tableta.pdf",
                        "url": None,
                    },
                    "location": {
                        "page": 2,
                        "page_label": "2",
                        "total_pages": None,
                        "start_index": 0,
                        "end_index": 30,
                    },
                    "excerpt": "Dosis máxima diaria en adultos: 4 g.",
                }
            )
        ],
    )

    chat = ChatService(
        document_retriever=FakeRetriever(),
        context_formatter=FakeFormatter(),
        answer_streamer=FakeStreamer(),
        safety_triage=SafetyTriageService(classifier_model=None),
        medicine_card_store=fake_store,
    )

    async def _run(prompt: str):
        return [ev async for ev in chat.stream([HumanMessage(content=prompt)])]

    # 1. Normal exact-fact turn hits medicine card without invoking retriever or LLM.
    events = asyncio.run(_run("¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta?"))
    assert retriever_called is False
    assert any(isinstance(e, CitationsAvailable) and e.citations[0].location.page == 2 for e in events)
    assert any(isinstance(e, TextDelta) and "4 g/día [S1]" in e.text for e in events)
    metrics = [e for e in events if isinstance(e, TurnMetricsReported)][-1]
    assert metrics.answer_source == "medicine_card"

    # 2. Urgent emergency still bypasses medicine cards and triggers SAMU 106 escalation.
    fake_store.lookup_for_chat.reset_mock()
    urgent_events = asyncio.run(
        _run("Tomé 15 tabletas de paracetamol 500 mg hace 1 hora y tengo náuseas, ¿cuál es la dosis máxima?")
    )
    assert any(isinstance(e, SafetyTriageApplied) and e.level == "urgent" for e in urgent_events)
    fake_store.lookup_for_chat.assert_not_called()


def test_anchor_field_to_chunk_repairs_wrong_page_from_verbatim_excerpt():
    chunks = [
        {"chunk_id": "ch-p1", "page": 1, "start_index": 0, "content": "Composición: cada tableta contiene paracetamol 500 mg."},
        {"chunk_id": "ch-p3", "page": 3, "start_index": 0, "content": "Contraindicaciones: hipersensibilidad al paracetamol o insuficiencia hepatocelular grave."},
    ]
    candidate = ExtractedFieldCandidate(
        field_type="contraindications",
        population="general",
        status="candidate",
        value_text="Hipersensibilidad al paracetamol o insuficiencia hepatocelular grave.",
        source_page=1,  # Wrong page guessed by LLM
        source_excerpt="hipersensibilidad al paracetamol o insuficiencia hepatocelular grave",
    )
    page, chunk_id, _ = _anchor_field_to_chunk(candidate, chunks)
    assert page == 3
    assert chunk_id == "ch-p3"


def test_an_invented_excerpt_is_replaced_by_the_real_passage():
    chunks = [{"chunk_id": "c1", "page": 1, "content": "La dosis máxima diaria es de 3 g de paracetamol en 24 horas."}]
    candidate = ExtractedFieldCandidate(
        field_type="max_daily_dose",
        population="adultos",
        status="candidate",
        value_text="4 g",
        source_page=1,
        source_excerpt="Los adultos pueden tomar hasta 4 g de paracetamol al día.",
    )
    assert _anchor_field_to_chunk(candidate, chunks) == (1, "c1", chunks[0]["content"])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("3 g (3000 mg)", True),
        ("3.000 mg al día", True),
        ("1 g por toma", True),
        ("4 g", False),
        ("4 g (8 tabletas de 500 mg)", False),
        ("Hipersensibilidad al paracetamol", True),
        ("Glaucoma, epilepsia y porfiria", False),
    ],
)
def test_values_must_be_stated_in_the_leaflet(value, expected):
    chunks = [
        {"content": "Tome 1 a 2 tabletas de 500 mg, o de 1 a 2 g, sin exceder 3 g en 24 horas."},
        {"content": "No tome este medicamento si tiene hipersensibilidad al paracetamol."},
    ]
    assert is_value_in_document(value, chunks) is expected
