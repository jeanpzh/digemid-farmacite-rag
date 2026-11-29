"""Voice endpoints that leave submission and answer generation to chat."""

from __future__ import annotations

import asyncio
from contextlib import closing
import logging

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.routers.chat import limiter
from app.services.mcp_service import redact_query_for_log
from app.services.turn_metrics import StageClock
from app.services.voice import PCM_BYTES_PER_SECOND, PCM_CONTENT_TYPE, WAVE_HEADER_BYTES, VoiceService, wav_to_pcm
from app.services.voice_text import speakable_text, split_for_polly
from app.settings import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/voice", tags=["voice"])
_NO_STORE = {"Cache-Control": "no-store"}


class SpeechRequest(BaseModel):
    text: str = Field(min_length=1)
    urgent: bool = False


def _service(request: Request) -> VoiceService:
    service = getattr(request.app.state, "voice_service", None)
    if service is None:
        raise HTTPException(503, "La voz no está habilitada.")
    return service


async def _read_bounded(request: Request, limit: int) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "El contenido supera el límite permitido.")
        data.extend(chunk)
    return bytes(data)


@router.get("/status")
async def voice_status(request: Request, response: Response):
    response.headers.update(_NO_STORE)
    service = getattr(request.app.state, "voice_service", None)
    return {
        "enabled": service is not None,
        "max_recording_seconds": (service.config if service else settings).voice_max_recording_seconds,
    }


@router.post("/transcribe")
@limiter.limit("10/minute")
async def transcribe(request: Request, response: Response):
    service = _service(request)
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "audio/wav":
        raise HTTPException(415, "Formato de audio permitido: WAV.")
    max_bytes = WAVE_HEADER_BYTES + service.config.voice_max_recording_seconds * PCM_BYTES_PER_SECOND
    audio = await _read_bounded(request, max_bytes)
    try:
        pcm = wav_to_pcm(audio)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None

    clock = StageClock()
    try:
        with clock.stage("transcribe"):
            transcript = await service.transcribe(pcm)
    except Exception as error:
        logger.warning("voice_transcribe_failed error_type=%s durations_ms=%s", type(error).__name__, clock.durations_ms)
        raise HTTPException(502, "No se pudo transcribir la grabación.") from None
    logger.info("voice_transcribed durations_ms=%s transcript=%s", clock.durations_ms, redact_query_for_log(transcript))
    response.headers.update(_NO_STORE)
    return {"transcript": transcript}


@router.post("/speak")
@limiter.limit("10/minute")
async def speak(request: Request):
    service = _service(request)
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Se requiere contenido JSON.")
    max_chars = service.config.voice_max_speech_chars
    raw = await _read_bounded(request, max_chars * 12 + 128)
    try:
        payload = SpeechRequest.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, "Se requiere el texto de la respuesta.") from None
    if len(payload.text) > max_chars:
        raise HTTPException(413, "La respuesta supera el límite para lectura por voz.")
    chunks = split_for_polly(speakable_text(payload.text, urgent=payload.urgent))
    if not chunks:
        raise HTTPException(422, "La respuesta no contiene texto para leer.")

    clock = StageClock()

    def stream():
        with clock.stage("synthesis"), closing(service.speech_chunks(chunks)) as audio:
            for data in audio:
                clock.mark("first_audio_byte")
                yield data

    audio = stream()
    try:
        first = await run_in_threadpool(next, audio, None)
        if first is None:
            raise RuntimeError("Polly returned an empty stream")
    except asyncio.CancelledError:
        audio.close()
        raise
    except Exception as error:
        logger.warning("voice_synthesis_failed error_type=%s durations_ms=%s", type(error).__name__, clock.durations_ms)
        raise HTTPException(502, "No se pudo generar el audio.") from None

    async def response_body():
        try:
            yield first
            while (data := await run_in_threadpool(next, audio, None)) is not None:
                yield data
        except Exception as error:
            logger.warning("voice_stream_failed error_type=%s", type(error).__name__)
            # End the HTTP stream abnormally so playback can report truncation.
            raise RuntimeError("Polly audio stream interrupted") from None
        finally:
            audio.close()
            logger.info("voice_synthesized durations_ms=%s marks_ms=%s", clock.durations_ms, clock.marks_ms)

    return StreamingResponse(
        response_body(),
        media_type=PCM_CONTENT_TYPE,
        headers={**_NO_STORE, "X-Accel-Buffering": "no"},
    )
