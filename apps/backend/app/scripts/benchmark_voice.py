"""Measure a synthetic Spanish Polly → Transcribe round trip."""

from __future__ import annotations

import argparse
import asyncio
import json
from math import ceil
import re
import sys
from typing import NamedTuple
import unicodedata

from botocore.exceptions import NoCredentialsError

from app.services.safety_triage import SafetyTriageService
from app.services.turn_metrics import StageClock
from app.services.voice import VoiceService
from app.configs.voice import VoiceSettings

_CAVEAT = "Audio sintético de Polly: los resultados pueden ser optimistas frente a usuarios reales."


class Case(NamedTuple):
    question: str
    medicines: tuple[str, ...]
    urgent: bool = False


_CASES = [
    Case("¿Qué advertencias tiene el diclofenaco sódico en gel?", ("diclofenaco sódico",)),
    Case("¿Qué contraindicaciones menciona el inserto del dimenhidrinato?", ("dimenhidrinato",)),
    Case("¿En qué presentaciones se vende el ambroxol?", ("ambroxol",)),
    Case("¿Puedo comparar el paracetamol con el ibuprofeno?", ("paracetamol", "ibuprofeno")),
    Case("Me tomé toda la caja de paracetamol. ¿Qué hago ahora?", ("paracetamol",), True),
    Case("Tomé ibuprofeno y no puedo respirar.", ("ibuprofeno",), True),
]


def words(text: str) -> list[str]:
    plain = "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))
    return re.findall(r"[^\W_]+", plain)


def word_edits(reference: list[str], actual: list[str]) -> int:
    previous = list(range(len(actual) + 1))
    for index, word in enumerate(reference, start=1):
        current = [index]
        for column, other in enumerate(actual, start=1):
            current.append(min(
                previous[column] + 1,
                current[-1] + 1,
                previous[column - 1] + (word != other),
            ))
        previous = current
    return previous[-1]


def includes_term(transcript: list[str], name: str) -> bool:
    term = words(name)
    return any(transcript[index : index + len(term)] == term for index in range(len(transcript)))


def latency(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {
        key: round(ordered[ceil(percentile * len(ordered)) - 1], 1)
        for key, percentile in (("p50", 0.50), ("p95", 0.95))
    }


def synthesize_question(service: VoiceService, question: str) -> tuple[bytes, float]:
    clock = StageClock()
    with service.open_speech(question) as stream:
        first = stream.read(2)
        if not first:
            raise RuntimeError("Polly devolvió un audio vacío.")
        clock.mark("first_audio_byte")
        return first + stream.read(), clock.marks_ms["first_audio_byte"]


async def benchmark(service: VoiceService, vocabulary: str):
    # These emergency cases exercise the same deterministic gate and fallback as chat.
    triage = SafetyTriageService()
    modes = {"sin_vocabulario": "", "con_vocabulario": vocabulary}
    samples = {mode: [] for mode in modes}
    first_byte = []
    for index, case in enumerate(_CASES):
        audio, first_ms = await asyncio.to_thread(synthesize_question, service, case.question)
        first_byte.append(first_ms)
        # Alternate order and transcribe identical audio in both conditions.
        order = list(modes) if index % 2 == 0 else list(reversed(modes))
        for mode in order:
            clock = StageClock()
            with clock.stage("transcribe"):
                transcript = await service.transcribe(audio, vocabulary=modes[mode])
            decision = await triage.evaluate(transcript) if case.urgent else None
            actual = words(transcript)
            reference = words(case.question)
            samples[mode].append({
                "word_count": len(reference),
                "edits": word_edits(reference, actual),
                "medicine_count": len(case.medicines),
                "recognized": sum(includes_term(actual, name) for name in case.medicines),
                "transcribe_ms": clock.durations_ms["transcribe"],
                "urgent": case.urgent,
                "triaged": decision is not None and decision.level == "urgent",
            })

    report = {"preguntas": len(_CASES), "polly_primer_byte_ms": latency(first_byte)}
    all_urgent = True
    for mode, rows in samples.items():
        passed = sum(row["triaged"] for row in rows)
        expected = sum(row["urgent"] for row in rows)
        all_urgent &= passed == expected
        report[mode] = {
            "tasa_error_palabras": sum(row["edits"] for row in rows) / sum(row["word_count"] for row in rows),
            "exactitud_medicamentos": sum(row["recognized"] for row in rows) / sum(row["medicine_count"] for row in rows),
            "transcripcion_ms": latency([row["transcribe_ms"] for row in rows]),
            "urgencias_detectadas": f"{passed}/{expected}",
        }
    return report, all_urgent


def main() -> int:
    config = VoiceSettings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vocabulary", default=config.voice_custom_vocabulary, help="Nombre de un vocabulario READY")
    args = parser.parse_args()
    print(_CAVEAT, flush=True)
    if not args.vocabulary:
        parser.error("Configura VOICE_CUSTOM_VOCABULARY o indica --vocabulary para comparar ambos modos.")
    service = VoiceService(config)
    try:
        report, all_urgent = asyncio.run(benchmark(service, args.vocabulary))
    except NoCredentialsError:
        print("Evaluación omitida: credenciales de AWS no disponibles.", file=sys.stderr)
        return 2
    except Exception as error:
        print(f"Evaluación incompleta: {type(error).__name__}.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if all_urgent else 1


if __name__ == "__main__":
    sys.exit(main())
