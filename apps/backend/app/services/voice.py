"""Amazon Transcribe WebSocket and Amazon Polly PCM streaming."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
import json
import logging
import struct
from threading import RLock
from typing import BinaryIO
from urllib.parse import urlencode
from zlib import crc32

import boto3
from botocore.auth import SigV4QueryAuth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.eventstream import EventStreamBuffer
from botocore.exceptions import NoCredentialsError
from websockets.asyncio.client import connect

from app.configs.voice import VoiceSettings

SAMPLE_RATE = 16000
PCM_BYTES_PER_SECOND = SAMPLE_RATE * 2
WAVE_HEADER_BYTES = 44
PCM_CONTENT_TYPE = "audio/pcm"

# Prevent library DEBUG logs from exposing the signed URL or audio frames.
_TRANSPORT_LOGGER = logging.getLogger("app.voice.transcribe_transport")
_TRANSPORT_LOGGER.disabled = True


# AWS EventStream type 7 is a UTF-8 header string prefixed by a uint16 length.
def _event_header(name: bytes, value: bytes) -> bytes:
    return struct.pack(f"!B{len(name)}sBH", len(name), name, 7, len(value)) + value


_AUDIO_HEADERS = b"".join((
    _event_header(b":content-type", b"application/octet-stream"),
    _event_header(b":event-type", b"AudioEvent"),
    _event_header(b":message-type", b"event"),
))


def audio_event(pcm: bytes) -> bytes:
    prelude = struct.pack("!II", 16 + len(_AUDIO_HEADERS) + len(pcm), len(_AUDIO_HEADERS))
    message = prelude + struct.pack("!I", crc32(prelude)) + _AUDIO_HEADERS + pcm
    return message + struct.pack("!I", crc32(message))


def wav_to_pcm(audio: bytes) -> bytes:
    """Validate a canonical mono, 16-bit, 16 kHz PCM WAV from the composer."""
    if len(audio) <= WAVE_HEADER_BYTES or len(audio) % 2:
        raise ValueError("La grabación está vacía o incompleta.")
    riff, size, wave, fmt, fmt_size, codec, channels, rate, byte_rate, align, bits, data, data_size = (
        struct.unpack_from("<4sI4s4sIHHIIHH4sI", audio)
    )
    if (
        (riff, wave, fmt, fmt_size, codec, channels, rate, byte_rate, align, bits, data)
        != (b"RIFF", b"WAVE", b"fmt ", 16, 1, 1, SAMPLE_RATE, PCM_BYTES_PER_SECOND, 2, 16, b"data")
        or size != len(audio) - 8
        or data_size != len(audio) - WAVE_HEADER_BYTES
    ):
        raise ValueError("Se requiere audio WAV PCM mono de 16 bits a 16 kHz.")
    return audio[WAVE_HEADER_BYTES:]


def presign_transcribe(session: boto3.Session, region: str, language: str, vocabulary: str) -> str:
    credentials = session.get_credentials()
    if credentials is None:
        raise NoCredentialsError()
    suffix = "amazonaws.com.cn" if region.startswith("cn-") else "amazonaws.com"
    query = {
        "language-code": language,
        "media-encoding": "pcm",
        "sample-rate": str(SAMPLE_RATE),
    }
    if vocabulary:
        query["vocabulary-name"] = vocabulary
    uri = f"wss://transcribestreaming.{region}.{suffix}:8443/stream-transcription-websocket"
    request = AWSRequest(method="GET", url=f"{uri}?{urlencode(query)}")
    SigV4QueryAuth(credentials.get_frozen_credentials(), "transcribe", region, expires=60).add_auth(request)
    return request.url


class VoiceService:
    def __init__(self, config: VoiceSettings):
        self.config = config
        self._session: boto3.Session | None = None
        self._polly = None
        self._session_lock = RLock()

    @property
    def session(self) -> boto3.Session:
        with self._session_lock:
            if self._session is None:
                self._session = boto3.Session(
                    profile_name=self.config.aws_profile,
                    region_name=self.config.voice_aws_region,
                )
            return self._session

    @property
    def polly(self):
        with self._session_lock:
            if self._polly is None:
                self._polly = self.session.client(
                    "polly",
                    config=Config(
                        connect_timeout=5, read_timeout=15,
                        retries={"mode": "standard", "total_max_attempts": 2},
                    ),
                )
            return self._polly

    async def transcribe(self, pcm: bytes, vocabulary: str | None = None) -> str:
        def signing_url():
            with self._session_lock:
                return presign_transcribe(
                    self.session,
                    self.config.voice_aws_region,
                    self.config.voice_transcribe_language,
                    self.config.voice_custom_vocabulary if vocabulary is None else vocabulary,
                )

        url = await asyncio.to_thread(signing_url)
        final_segments: list[str] = []
        async with asyncio.timeout(self.config.voice_max_recording_seconds + 10), connect(
            url, open_timeout=5, close_timeout=1, compression=None, logger=_TRANSPORT_LOGGER,
        ) as socket:
            async def send_audio() -> None:
                chunk_size = PCM_BYTES_PER_SECOND // 10
                for offset in range(0, len(pcm), chunk_size):
                    await socket.send(audio_event(pcm[offset : offset + chunk_size]))
                    await asyncio.sleep(0)
                await socket.send(audio_event(b""))

            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(send_audio())
                decoder = EventStreamBuffer()
                async for frame in socket:
                    if not isinstance(frame, bytes):
                        raise RuntimeError("Unexpected Transcribe frame")
                    decoder.add_data(frame)
                    for event in decoder:
                        if event.headers.get(":message-type") != "event":
                            raise RuntimeError("Transcribe returned an error event")
                        if event.headers.get(":event-type") != "TranscriptEvent":
                            continue
                        for result in json.loads(event.payload)["Transcript"]["Results"]:
                            if not result["IsPartial"] and result["Alternatives"]:
                                final_segments.append(result["Alternatives"][0]["Transcript"])
        return " ".join(final_segments).strip()

    def open_speech(self, text: str) -> BinaryIO:
        response = self.polly.synthesize_speech(
            Text=text,
            TextType="text",
            Engine=self.config.voice_polly_engine,
            VoiceId=self.config.voice_polly_voice_id,
            OutputFormat="pcm",
            SampleRate=str(SAMPLE_RATE),
        )
        return response["AudioStream"]

    def speech_chunks(self, chunks: list[str]) -> Iterator[bytes]:
        for text in chunks:
            with self.open_speech(text) as audio:
                first_sample = audio.read(2)
                if not first_sample:
                    raise RuntimeError("Polly returned an empty stream")
                yield first_sample
                while data := audio.read(3200):
                    yield data
