"""REST API for medicine box photo identification and manual-correction rematching (#7)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from app.services.medicine_photo import (
    ALLOWED_CONTENT_TYPES,
    MAX_PHOTO_BYTES,
    ExtractedMedicinePackage,
    MedicinePhotoService,
    PhotoIdentifyResponse,
)

router = APIRouter(prefix="/medicine-photo", tags=["medicine-photo"])


def _get_service(request: Request) -> MedicinePhotoService:
    svc = getattr(request.app.state, "medicine_photo_service", None)
    if svc is None:
        raise HTTPException(
            status_code=503,
            detail="El servicio de identificación por foto no está habilitado.",
        )
    return svc


@router.post("/identify", response_model=PhotoIdentifyResponse)
async def identify_medicine_box_photo(
    request: Request,
    file: UploadFile = File(...),
):
    svc = _get_service(request)
    content_type = (file.content_type or "").lower().split(";")[0].strip()
    if content_type and content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Formato no soportado. Sube una imagen JPG, PNG o WEBP.",
        )

    raw_bytes = await file.read(MAX_PHOTO_BYTES + 1)
    if len(raw_bytes) > MAX_PHOTO_BYTES:
        raise HTTPException(
            status_code=413,
            detail="La imagen supera el límite máximo permitido de 6 MB.",
        )

    try:
        return await asyncio.to_thread(svc.identify_photo, raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo analizar la imagen en este momento: {exc}",
        ) from exc


@router.post("/rematch", response_model=PhotoIdentifyResponse)
async def rematch_medicine_box_fields(
    payload: ExtractedMedicinePackage,
    request: Request,
):
    svc = _get_service(request)
    return await asyncio.to_thread(svc.rematch_fields, payload)
