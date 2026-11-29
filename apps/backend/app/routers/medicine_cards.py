"""REST API for structured per-medicine cards extraction, listing, and human review (#5)."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.db import engine
from app.services.medicine_card_store import CardStatus, FieldStatus, MedicineCardStore
from app.settings import settings

router = APIRouter(prefix="/medicine-cards", tags=["medicine-cards"])


class UpdateMedicineFieldRequest(BaseModel):
    status: FieldStatus | None = None
    value_text: str | None = Field(default=None, max_length=2000)
    numeric_value: float | None = None
    unit: str | None = Field(default=None, max_length=120)
    qualifier: str | None = Field(default=None, max_length=2000)
    source_page: int | None = Field(default=None, ge=1)
    reviewer_note: str | None = Field(default=None, max_length=1000)
    reviewed_by: str = Field(default="revisor", min_length=1, max_length=120)


class ApproveCardRequest(BaseModel):
    reviewed_by: str = Field(default="revisor", min_length=1, max_length=120)


class CompareDocumentsRequest(BaseModel):
    left_document_id: int = Field(ge=1)
    right_document_id: int = Field(ge=1)
    population_focus: Literal["general", "adultos", "pediatrico", "embarazo"] = "general"


def _get_store(request: Request) -> MedicineCardStore:
    store = getattr(request.app.state, "medicine_card_store", None)
    if store is None:
        store = MedicineCardStore(
            db_engine=engine(),
            collection=settings.vector_collection,
            enabled=settings.medicine_cards_enabled,
        )
        request.app.state.medicine_card_store = store
    return store


@router.get("")
async def list_medicine_cards(
    request: Request,
    status: CardStatus | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
):
    store = _get_store(request)
    cards = await asyncio.to_thread(store.list_cards, status=status, search=search)
    return {"cards": cards, "total": len(cards)}


@router.get("/documents")
async def list_extractable_documents():
    """Return published DIGEMID documents alongside their current medicine card status."""
    def _query():
        with engine().connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT
                        d.id AS document_id,
                        d.filename,
                        d.doc_hash,
                        d.source_url,
                        c.id AS card_id,
                        c.display_name,
                        c.status AS card_status,
                        c.updated_at AS card_updated_at
                    FROM rag.documents d
                    LEFT JOIN rag.medicine_cards c
                      ON c.document_id = d.id
                     AND c.collection = d.collection
                    WHERE d.collection = :collection
                      AND d.publication = 'published'
                      AND d.status = 'indexed'
                    ORDER BY d.filename ASC
                    """
                ),
                {"collection": settings.vector_collection},
            ).mappings().all()
        return [
            {
                "document_id": int(r["document_id"]),
                "filename": str(r["filename"]),
                "doc_hash": str(r["doc_hash"]),
                "source_url": r["source_url"],
                "card_id": int(r["card_id"]) if r["card_id"] is not None else None,
                "display_name": r["display_name"],
                "card_status": r["card_status"],
                "card_updated_at": r["card_updated_at"].isoformat() if r["card_updated_at"] else None,
            }
            for r in rows
        ]

    docs = await asyncio.to_thread(_query)
    return {"documents": docs, "total": len(docs)}


@router.post("/compare")
async def compare_medicine_documents(
    payload: CompareDocumentsRequest,
    request: Request,
):
    comparison_service = getattr(request.app.state, "medicine_comparison", None)
    if comparison_service is None:
        raise HTTPException(
            status_code=503,
            detail="El servicio de comparación de medicamentos no está inicializado.",
        )
    if payload.left_document_id == payload.right_document_id:
        raise HTTPException(
            status_code=400,
            detail="Selecciona dos presentaciones distintas para comparar.",
        )
    result = await comparison_service.compare_document_ids(
        payload.left_document_id,
        payload.right_document_id,
        population_focus=payload.population_focus,
    )
    return {
        "comparison": result.comparison.model_dump(mode="json"),
        "citations": [c.model_dump(mode="json") for c in result.citations],
        "summary_markdown": result.summary_markdown,
    }


@router.get("/{card_id}")
async def get_medicine_card(card_id: int, request: Request):
    store = _get_store(request)
    card = await asyncio.to_thread(store.get_card, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="Ficha de medicamento no encontrada.")
    return card


@router.post("/extract/{document_id}")
async def extract_medicine_card(document_id: int, request: Request):
    extractor = getattr(request.app.state, "medicine_card_extractor", None)
    if extractor is None:
        raise HTTPException(
            status_code=503,
            detail="El extractor de fichas de medicamentos no está inicializado.",
        )
    try:
        card = await extractor.extract_for_document(document_id, auto_review=False)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return card


@router.patch("/fields/{field_id}")
async def update_medicine_field(
    field_id: int,
    payload: UpdateMedicineFieldRequest,
    request: Request,
):
    store = _get_store(request)
    updated = await asyncio.to_thread(
        store.update_field,
        field_id,
        status=payload.status,
        value_text=payload.value_text,
        numeric_value=payload.numeric_value,
        unit=payload.unit,
        qualifier=payload.qualifier,
        source_page=payload.source_page,
        reviewer_note=payload.reviewer_note,
        reviewed_by=payload.reviewed_by,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Campo de ficha no encontrado.")
    return updated


@router.post("/{card_id}/approve-all")
async def approve_all_medicine_card_fields(
    card_id: int,
    payload: ApproveCardRequest,
    request: Request,
):
    store = _get_store(request)
    card = await asyncio.to_thread(
        store.approve_all_candidates,
        card_id,
        reviewed_by=payload.reviewed_by,
    )
    if card is None:
        raise HTTPException(status_code=404, detail="Ficha de medicamento no encontrada.")
    return card
