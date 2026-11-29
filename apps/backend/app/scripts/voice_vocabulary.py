"""Build a Transcribe vocabulary from the DIGEMID corpus and optionally register it."""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import urlparse

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text

from app.services.voice import VoiceService
from app.configs.voice import VoiceSettings

_HEADER = "Phrase\tSoundsLike\tIPA\tDisplayAs\n"
_SPANISH_WORD = re.compile(r"[a-zA-ZáéíóúÁÉÍÓÚñÑü]+(?:'[a-zA-ZáéíóúÁÉÍÓÚñÑü]+)*")
_FORM = re.compile(
    r"\b(?:soluci[oó]n|susp(?:ensi[oó]n)?|jarabe|tabletas?|tab|c[aá]psulas?|cap|"
    r"comprimidos?|gel|crema|gotas?|polvo|ung[üu]ento|emulsi[oó]n|locion|spray|"
    r"supositorios?|inserto|prospecto|ficha)\b",
    re.I,
)
_STRENGTH = re.compile(r"[0-9]+(?:[.,][0-9]+)?\s*(?:mg|mcg|g|ml|l|ui|%)?(?![a-z])", re.I)
_SEPARATOR = re.compile(r"\s*(?:\+|/|;|,)\s*")
_BENCHMARK_CASES = Path(__file__).parents[2] / "evals/digemid_medicine_cards_benchmark.json"


def name_from_filename(filename: str) -> str:
    name = Path(filename).stem.replace("_", " ")
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    # Keep all terms before the dosage form and strip strengths on combination labels.
    return _STRENGTH.sub(" ", _FORM.split(name, maxsplit=1)[0]).strip()


def vocabulary_table(names: Iterable[str]) -> str:
    rows: dict[str, str] = {}
    for name in names:
        for part in _SEPARATOR.split(unicodedata.normalize("NFC", name).replace("’", "'").replace("Ü", "ü")):
            display = " ".join(_SPANISH_WORD.findall(_STRENGTH.sub(" ", part)))
            phrase = display.replace(" ", "-")
            if not 2 <= len(phrase) <= 256:
                continue
            key = phrase.casefold()
            if key not in rows or display < rows[key]:
                rows[key] = display
    if not rows:
        raise ValueError("No se encontraron nombres válidos en el corpus.")
    table = _HEADER + "".join(
        f"{display.replace(' ', '-')}\t\t\t{display}\n"
        for _, display in sorted(rows.items())
    )
    if len(table.encode("utf-8")) > 50_000:
        raise ValueError("El vocabulario supera el límite de 50 KB de Amazon Transcribe.")
    return table


def corpus_names() -> Iterator[str]:
    from app.db import engine
    from app.settings import settings

    with engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT d.filename, c.display_name, c.active_ingredient, c.secondary_ingredients
            FROM rag.documents d
            LEFT JOIN rag.medicine_cards c
              ON c.document_id = d.id AND c.collection = d.collection AND c.doc_hash = d.doc_hash
              AND c.status = 'reviewed'
            WHERE d.publication = 'published' AND d.collection = :collection
        """), {"collection": settings.vector_collection})
        for filename, display_name, ingredient, secondary in rows:
            if display_name:
                yield _FORM.split(display_name, maxsplit=1)[0]
            else:
                yield name_from_filename(filename)
            if ingredient:
                yield ingredient
            yield from secondary or ()


def benchmark_names() -> Iterator[str]:
    for case in json.loads(_BENCHMARK_CASES.read_text(encoding="utf-8")):
        if filename := case.get("expected_filename"):
            yield name_from_filename(filename)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="Generate a local UTF-8 vocabulary table")
    build.add_argument("output", type=Path)
    build.add_argument("--benchmark-seed", action="store_true", help="Use checked-in benchmark filenames without a database")
    register = commands.add_parser("register", help="Create or replace an AWS vocabulary from an uploaded table")
    register.add_argument("--name", required=True)
    register.add_argument("--s3-uri", required=True)
    register.add_argument("--update", action="store_true")
    status = commands.add_parser("status", help="Check whether the AWS vocabulary is READY")
    status.add_argument("--name", required=True)
    args = parser.parse_args()

    try:
        if args.command == "build":
            names = benchmark_names() if args.benchmark_seed else corpus_names()
            args.output.write_text(vocabulary_table(names), encoding="utf-8")
            print(f"Tabla de vocabulario generada en {args.output}.")
            return 0

        config = VoiceSettings()
        client = VoiceService(config).session.client("transcribe")
        if args.command == "status":
            response = client.get_vocabulary(VocabularyName=args.name)
            print(f"Estado del vocabulario: {response['VocabularyState']}")
            return 0 if response["VocabularyState"] == "READY" else 1

        uri = urlparse(args.s3_uri)
        if uri.scheme != "s3" or not uri.netloc or not uri.path.endswith(".txt"):
            parser.error("--s3-uri debe apuntar a un objeto s3://bucket/key.txt.")
        operation = client.update_vocabulary if args.update else client.create_vocabulary
        response = operation(
            VocabularyName=args.name,
            LanguageCode=config.voice_transcribe_language,
            VocabularyFileUri=args.s3_uri,
        )
        print(f"Estado del vocabulario: {response['VocabularyState']}")
        return 0
    except (BotoCoreError, ClientError, OSError, ValueError) as error:
        print(f"No se pudo completar la operación: {type(error).__name__}.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
