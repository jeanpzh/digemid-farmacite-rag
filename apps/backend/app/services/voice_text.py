"""Spanish narration for the answer already rendered by chat."""

import re

from num2words import num2words

from app.services.safety_triage import PERU_EMERGENCY_CONTACTS

POLLY_CHUNK_LIMIT = 2500

_DIGITS = "cero uno dos tres cuatro cinco seis siete ocho nueve".split()
_UNITS = {
    "mg": ("miligramo", "miligramos"),
    "mcg": ("microgramo", "microgramos"),
    "µg": ("microgramo", "microgramos"),
    "μg": ("microgramo", "microgramos"),
    "ug": ("microgramo", "microgramos"),
    "g": ("gramo", "gramos"),
    "kg": ("kilogramo", "kilogramos"),
    "ml": ("mililitro", "mililitros"),
    "l": ("litro", "litros"),
    "h": ("hora", "horas"),
    "min": ("minuto", "minutos"),
    "ui": ("unidad internacional", "unidades internacionales"),
    "iu": ("unidad internacional", "unidades internacionales"),
    "día": ("día", "días"),
    "dia": ("día", "días"),
    "dosis": ("dosis", "dosis"),
}
_NUMBER = r"(?:[1-9][0-9]{0,2}(?:[ \u00a0\u202f][0-9]{3})+|[0-9]+)(?:[.,][0-9]+)*"
_UNIT = rf"(?:{'|'.join(_UNITS)})(?!\w)"
_MEASUREMENT = re.compile(rf"(?<![\w.,])({_NUMBER})\s*({_UNIT})", re.I)
_PER_UNIT = re.compile(rf"(?<=[a-záéíóú])\s*/\s*({_UNIT})", re.I)
_INTERVAL = re.compile(rf"\bc\s*/\s*({_NUMBER})\s*h\b", re.I)
_DECIMAL = re.compile(r"(?<![\w.,])([0-9]+[.,][0-9]+(?:[.,][0-9]+)*)(?!\w|[.,][0-9])")
_CHAIN_HEAD = re.compile(rf"\b({_UNIT})(?= por )", re.I)


def _integer(value: str, *, before_unit: bool = False) -> str:
    if len(value) > 9 or (len(value) > 1 and value.startswith("0")):
        return " ".join(_DIGITS[int(digit)] for digit in value)
    words = num2words(int(value), lang="es")
    if before_unit:
        return re.sub(r"(?:veintiuno| y uno|\buno)$", lambda m: {
            "veintiuno": "veintiún", " y uno": " y un", "uno": "un",
        }[m[0]], words)
    return words


def _quantity(value: str) -> str:
    if " " in value and all(group.isascii() and group.isdigit() for group in value.split(" ")):
        groups = " espacio ".join(_integer(group) for group in value.split(" "))
        return f"verifica los espacios en el texto: {groups}"
    value = "".join(value.split())
    if value.isdigit():
        return _integer(value, before_unit=True)

    groups = re.split(r"([.,])", value)
    if len(groups) == 3:
        integer, separator, fraction = groups
        separator_word = "coma" if separator == "," else "punto"
        digits = " ".join(_DIGITS[int(digit)] for digit in fraction)
        spoken = f"{_integer(integer)} {separator_word} {digits}"
        if len(fraction) != 3 or integer.startswith("0") or len(integer) > 3:
            return spoken
        # Both decimal and thousands conventions occur in the source material.
        return f"verifica el separador en el texto: {spoken}"

    separators = {",": "coma", ".": "punto"}
    digits_with_separators = [
        separators[char] if char in separators else _DIGITS[int(char)]
        for char in value
    ]
    return "verifica los separadores en el texto: " + " ".join(digits_with_separators)


def speakable_text(answer: str, *, urgent: bool = False) -> str:
    # Strip presentation markup while retaining numeric qualifiers and list numbers.
    text = re.sub(r"\[S[0-9]+\]", " ", answer, flags=re.I)
    text = re.sub(r"\[([^\]\n]+)\]\(https?://[^)\s]+\)", r"\1", text)
    text = re.sub(r"(?m)^\s*(?:#{1,6}\s+|[-*]\s+|>(?!\s*[=0-9])\s*)", "", text)
    text = re.sub(r"\*\*|__|\x60", "", text)
    text = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", text)
    text = re.sub(rf"(?<=[0-9])\s*[-–—]\s*(?={_NUMBER}\s*{_UNIT})", " a ", text, flags=re.I)
    text = re.sub(r"(?<![\w0-9])[-−](?=[0-9])", "menos ", text)
    text = re.sub(r"(<=|>=|[<>≤≥])\s*(?=[0-9])", lambda m: {
        "<": "menor que ", ">": "mayor que ",
        "<=": "menor o igual que ", "≤": "menor o igual que ",
        ">=": "mayor o igual que ", "≥": "mayor o igual que ",
    }[m[1]], text)
    text = _INTERVAL.sub(
        lambda m: "cada una hora" if m[1] == "1" else f"cada {_quantity(m[1])} horas", text
    )
    # Expand chains such as mg/kg/día and concentrations such as mg/5 ml.
    def measurement(match: re.Match[str]) -> str:
        value, unit = match.groups()
        singular, plural = _UNITS[unit.lower()]
        spoken = _quantity(value)
        if value == "1" and unit.lower() in {"h", "ui", "iu", "dosis"}:
            spoken = "una"
        return f"{spoken} {singular if value == '1' else plural}"

    text = re.sub(rf"(?<=[a-záéíóú])\s*/\s*(?={_NUMBER}\s*{_UNIT})", " por ", text, flags=re.I)
    text = _MEASUREMENT.sub(measurement, text)
    # Match each denominator, including adjacent denominators in the same chain.
    text = _PER_UNIT.sub(lambda m: f" por {_UNITS[m[1].lower()][0]}", text)
    text = _CHAIN_HEAD.sub(lambda m: _UNITS[m[1].lower()][1], text)
    text = _DECIMAL.sub(lambda m: _quantity(m[0]), text)
    text = re.sub(r"[ \t]+([.,;:!?])", r"\1", text)
    text = " ".join(text.split())
    if urgent:
        contacts = []
        for contact in PERU_EMERGENCY_CONTACTS:
            number = contact["number"]
            label = contact["label"].split(" (", 1)[0]
            if number in label:
                label = "Línea de Salud del MINSA"
            digits = ", ".join(_DIGITS[int(digit)] for digit in number)
            contacts.append(f"{label}, {digits}.")
        guidance = "Posible emergencia médica. Acude de inmediato a emergencias o llama ahora."
        text = " ".join([guidance, *contacts, text]).strip()
    return text


def split_for_polly(text: str, limit: int = POLLY_CHUNK_LIMIT) -> list[str]:
    """Prefer sentence boundaries; split long tokens only when unavoidable."""
    chunks = []
    while len(text) > limit:
        ends = list(re.finditer(r"[.!?]\s+", text[: limit + 1]))
        boundary = ends[-1].start() + 1 if ends else text.rfind(" ", 0, limit + 1)
        if boundary <= 0:
            boundary = limit
        chunks.append(text[:boundary].rstrip())
        text = text[boundary:].lstrip()
    if text:
        chunks.append(text)
    return chunks
