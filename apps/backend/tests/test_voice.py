from contextlib import asynccontextmanager
import asyncio
from io import BytesIO
from pathlib import Path
import json
import logging
import struct
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock, Mock
from wave import open as open_wave

import boto3
from botocore.eventstream import EventStreamBuffer
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.routers.voice import limiter, router
from app.scripts.benchmark_voice import _CASES, benchmark, includes_term, latency, word_edits, words
from app.scripts.voice_vocabulary import benchmark_names, name_from_filename, vocabulary_table
from app.services import voice
from app.services.voice import VoiceService, presign_transcribe
from app.services.voice_text import POLLY_CHUNK_LIMIT, speakable_text, split_for_polly
from app.settings import settings


def wav(frames: int = 32, *, channels: int = 1, rate: int = 16000) -> bytes:
    output = BytesIO()
    with open_wave(output, "wb") as recording:
        recording.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        recording.writeframes(b"\x01\x00" * frames * channels)
    return output.getvalue()


@pytest.fixture
def api():
    service = VoiceService(settings.model_copy(update={"voice_max_recording_seconds": 1}))
    service.transcribe = AsyncMock(return_value="Mi consulta privada")
    service._polly = Mock()
    app = FastAPI()
    app.state.limiter = limiter
    app.state.voice_service = service
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.include_router(router)
    limiter.reset()
    with TestClient(app) as client:
        yield client, service
    limiter.reset()


def test_disabled_voice(api):
    client, _ = api
    client.app.state.voice_service = None
    status = client.get("/voice/status")
    assert status.json()["enabled"] is False
    assert status.headers["cache-control"] == "no-store"
    assert client.post("/voice/transcribe").status_code == 503
    assert client.post("/voice/speak").status_code == 503


def test_transcribe_validates_and_does_not_persist_audio(api, caplog, tmp_path, monkeypatch):
    client, service = api
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    headers = {"Content-Type": "audio/wav"}
    assert client.post("/voice/transcribe", content=wav()).status_code == 415
    for malformed in [b"", wav()[:-2], wav(channels=2), wav(rate=44100), b"not wav" * 12]:
        assert client.post("/voice/transcribe", content=malformed, headers=headers).status_code == 422
    assert client.post("/voice/transcribe", content=wav(16001), headers=headers).status_code == 413
    service.transcribe.assert_not_called()
    with caplog.at_level(logging.INFO):
        response = client.post("/voice/transcribe", content=wav(16000), headers=headers)
    assert response.json() == {"transcript": "Mi consulta privada"}
    assert response.headers["cache-control"] == "no-store"
    service.transcribe.assert_awaited_once_with(b"\x01\x00" * 16000)
    assert list(tmp_path.iterdir()) == []
    assert "Mi consulta privada" not in caplog.text
    assert "query_sha256_12" in caplog.text
    assert "query_len': 19" in caplog.text
    assert "durations_ms" in caplog.text


def test_voice_errors_do_not_echo_transcripts(api, caplog):
    client, service = api
    service.transcribe.side_effect = RuntimeError("sensitive transcript fragment")
    response = client.post("/voice/transcribe", content=wav(), headers={"Content-Type": "audio/wav"})
    assert response.status_code == 502
    assert "sensitive transcript fragment" not in response.text + caplog.text
    response = client.post("/voice/speak", content='{"text":123,"private":"sensitive"}', headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert "sensitive" not in response.text


def test_voice_uses_chat_rate_limit(api):
    client, _ = api
    for _ in range(10):
        response = client.post("/voice/transcribe", content=wav(), headers={"Content-Type": "audio/wav"})
        assert response.status_code == 200
    response = client.post("/voice/transcribe", content=wav(), headers={"Content-Type": "audio/wav"})
    assert response.status_code == 429
    assert "retry-after" in response.headers


def test_speak_streams_uses_chunks_and_closes_polly_bodies(api, caplog):
    client, service = api
    audio = [BytesIO(b"\x01\x00"), BytesIO(b"\x02\x00"), BytesIO(b"\x03\x00")]
    service.polly.synthesize_speech.side_effect = [{"AudioStream": body} for body in audio]
    with caplog.at_level(logging.INFO):
        response = client.post("/voice/speak", json={"text": "Texto reservado. " * 360 + "Fin.", "urgent": True})
    assert response.status_code == 200
    assert response.content == b"\x01\x00\x02\x00\x03\x00"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"] == "audio/pcm"
    assert all(body.closed for body in audio)
    requests = [call.kwargs for call in service.polly.synthesize_speech.call_args_list]
    assert all(request["TextType"] == "text" for request in requests)
    assert all(request["VoiceId"] == "Lupe" and request["Engine"] == "neural" for request in requests)
    assert all(request["OutputFormat"] == "pcm" and request["SampleRate"] == "16000" for request in requests)
    assert all(len(request["Text"]) <= POLLY_CHUNK_LIMIT for request in requests)
    assert requests[0]["Text"].index("SAMU") < requests[0]["Text"].index("Texto reservado")
    assert "first_audio_byte" in caplog.text
    assert "Texto reservado" not in caplog.text


def test_speak_validates_before_calling_polly(api):
    client, service = api
    assert client.post("/voice/speak", json={"text": "ó" * 12001}).status_code == 413
    assert client.post("/voice/speak", json={"text": " [S1] "}).status_code == 422
    service.polly.synthesize_speech.assert_not_called()
    service.polly.synthesize_speech.side_effect = RuntimeError("sensitive AWS exception")
    response = client.post("/voice/speak", json={"text": "Texto de prueba"})
    assert response.status_code == 502
    assert "sensitive" not in response.text


@pytest.mark.parametrize(("written", "spoken"), [
    ("**500 mg** cada noche [S1].", "quinientos miligramos cada noche."),
    ("Dosis c/8h y luego c/1h.", "Dosis cada ocho horas y luego cada una hora."),
    ("2,05 ml o 0,125 g", "dos coma cero cinco mililitros o cero coma uno dos cinco gramos"),
    ("10 mg/kg/día", "diez miligramos por kilogramo por día"),
    ("mg / kg / día", "miligramos por kilogramo por día"),
    ("100 mg/5 ml", "cien miligramos por cinco mililitros"),
    ("12\u202f000 mg", "doce mil miligramos"),
    ("1 500 mg", "verifica los espacios en el texto: uno espacio quinientos miligramos"),
    ("3,000 mg", "verifica el separador en el texto: tres coma cero cero cero miligramos"),
    ("1.000 mg", "verifica el separador en el texto: uno punto cero cero cero miligramos"),
    ("1.234,56 mg", "verifica los separadores en el texto: uno punto dos tres cuatro coma cinco seis miligramos"),
    ("> 20–30 mg", "mayor que 20 a treinta miligramos"),
    ("-2 mg", "menos dos miligramos"),
    ("010 mg; SAMU 106; a los 18 años", "cero uno cero miligramos; SAMU 106; a los 18 años"),
    ("No superar 37,5.", "No superar treinta y siete coma cinco."),
])
def test_speakable_text_preserves_quantities(written, spoken):
    assert speakable_text(written) == spoken


def test_emergency_audio_orders_guidance_contacts_then_answer():
    spoken = speakable_text("Detalles del caso [S12].", urgent=True)
    assert spoken.startswith("Posible emergencia médica. Acude de inmediato")
    assert "SAMU, uno, cero, seis. Bomberos, uno, uno, seis. Línea de Salud del MINSA, uno, uno, tres." in spoken
    assert spoken.index("Línea de Salud del MINSA") < spoken.index("Detalles del caso")


def test_chunking_keeps_all_answer_text_and_prefers_sentences():
    text = "Primera. Segunda frase. " + "x" * 40
    chunks = split_for_polly(text, limit=24)
    assert chunks == ["Primera. Segunda frase.", "x" * 24, "x" * 16]
    assert split_for_polly("a" * POLLY_CHUNK_LIMIT) == ["a" * POLLY_CHUNK_LIMIT]


def test_vocabulary_uses_spanish_phrase_rules_and_dedupes():
    assert name_from_filename("DICLOFENACO_SODICO_Gel.pdf") == "DICLOFENACO SODICO"
    assert name_from_filename("Dimenhidrinato 50mg Tableta.pdf") == "Dimenhidrinato"
    table = vocabulary_table(["diclofenaco so\u0301dico", "diclofenaco sódico", "Cafeína 65 mg", "Cefalexina + Loratadina"])
    assert table.splitlines() == [
        "Phrase\tSoundsLike\tIPA\tDisplayAs",
        "Cafeína\t\t\tCafeína",
        "Cefalexina\t\t\tCefalexina",
        "diclofenaco-sódico\t\t\tdiclofenaco sódico",
        "Loratadina\t\t\tLoratadina",
    ]
    seed = Path(__file__).parents[1] / "evals/digemid_voice_vocabulary.txt"
    assert seed.read_text(encoding="utf-8") == vocabulary_table(benchmark_names())


def test_benchmark_uses_word_boundaries_and_reports_percentiles():
    assert words("¿Tomó diclofenaco sódico?") == ["tomo", "diclofenaco", "sodico"]
    assert not includes_term(["naproxenoide"], "naproxeno")
    assert includes_term(["tomo", "diclofenaco", "sodico"], "diclofenaco sódico")
    assert word_edits(["a", "b", "c"], ["z", "a", "d"]) == 3
    assert latency([6.0, 5.0, 1.2, 2.0]) == {"p50": 2.0, "p95": 6.0}


def test_benchmark_compares_identical_audio_and_runs_emergency_triage():
    service = Mock(spec=VoiceService)
    service.open_speech.side_effect = lambda text: BytesIO(text.encode())
    service.transcribe = AsyncMock(side_effect=lambda audio, vocabulary: audio.decode())
    report, all_urgent = asyncio.run(benchmark(service, "digemid"))
    assert all_urgent
    assert report["preguntas"] == len(_CASES)
    for mode in ["sin_vocabulario", "con_vocabulario"]:
        assert report[mode]["urgencias_detectadas"] == "2/2"
        assert report[mode]["tasa_error_palabras"] == 0.0
        assert report[mode]["exactitud_medicamentos"] == 1.0
    for first, second in zip(
        service.transcribe.await_args_list[::2], service.transcribe.await_args_list[1::2], strict=True,
    ):
        assert first.args == second.args
        assert {first.kwargs["vocabulary"], second.kwargs["vocabulary"]} == {"", "digemid"}


def test_presigned_transcribe_url_uses_websocket_operation():
    session = Mock(spec=boto3.Session)
    fake = boto3.Session(aws_access_key_id="example", aws_secret_access_key="example", aws_session_token="fake+token")
    session.get_credentials.return_value = fake.get_credentials()
    url = urlparse(presign_transcribe(session, "us-east-1", "es-US", "digemid"))
    query = parse_qs(url.query)
    assert url.scheme == "wss"
    assert url.netloc == "transcribestreaming.us-east-1.amazonaws.com:8443"
    assert url.path == "/stream-transcription-websocket"
    assert query["X-Amz-SignedHeaders"] == ["host"]
    assert query["X-Amz-Security-Token"] == ["fake+token"]
    assert query["language-code"] == ["es-US"]
    assert query["vocabulary-name"] == ["digemid"]
    assert "vocabulary-name" not in presign_transcribe(session, "us-east-1", "es-ES", "")


def test_transcribe_streams_100ms_frames_and_collects_only_final_segments(monkeypatch):
    sent = []
    complete = asyncio.Event()

    def transcript_event(results):
        # Build a service EventStream frame using the same wire encoding.
        from zlib import crc32

        headers = voice._event_header(b":message-type", b"event") + voice._event_header(b":event-type", b"TranscriptEvent")
        payload = json.dumps({"Transcript": {"Results": results}}).encode()
        prelude = struct.pack("!II", 16 + len(headers) + len(payload), len(headers))
        message = prelude + struct.pack("!I", crc32(prelude)) + headers + payload
        return message + struct.pack("!I", crc32(message))

    class Socket:
        async def send(self, frame):
            reader = EventStreamBuffer()
            reader.add_data(frame)
            event, = list(reader)
            assert event.headers[":event-type"] == "AudioEvent"
            sent.append(event.payload)
            if not event.payload:
                complete.set()

        async def __aiter__(self):
            await complete.wait()
            yield transcript_event([
                {"IsPartial": True, "Alternatives": [{"Transcript": "borrador"}]},
                {"IsPartial": False, "Alternatives": [{"Transcript": "texto final"}]},
            ])
            yield transcript_event([
                {"IsPartial": False, "Alternatives": [{"Transcript": "segunda parte"}]},
            ])

    @asynccontextmanager
    async def connect(url, **kwargs):
        assert url == "wss://example.test"
        yield Socket()

    presign = Mock(return_value="wss://example.test")
    monkeypatch.setattr(voice, "presign_transcribe", presign)
    monkeypatch.setattr(voice, "connect", connect)
    service = VoiceService(settings.model_copy(update={"voice_custom_vocabulary": "default-vocab"}))
    service._session = Mock()
    samples = b"\x01\x00" * 1800
    assert asyncio.run(service.transcribe(samples)) == "texto final segunda parte"
    assert sent == [samples[:3200], samples[3200:], b""]
    assert presign.call_args.args[3] == "default-vocab"
