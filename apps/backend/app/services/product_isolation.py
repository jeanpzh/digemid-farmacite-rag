"""Keep combination products from answering questions about one of their ingredients.

A leaflet for "paracetamol 500 mg + ibuprofeno 200 mg" matches a question about
"ibuprofeno 200 mg" on both name and strength, but its dosing rules differ from the
single-ingredient leaflet. Products are identified by filename, so an ingredient
missing from `_INGREDIENT_ALIASES` leaves that document in the results.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from langchain_core.documents import Document

ScoredDocuments = list[tuple[Document, float]]

_INGREDIENT_ALIASES: dict[str, tuple[str, ...]] = {
    "acido acetilsalicilico": ("acido acetilsalicilico", "aspirina", "aas"),
    "ambroxol": ("ambroxol",),
    "bencidamina": ("bencidamina",),
    "butilbromuro": ("butilbromuro", "nbutilbromuro", "hioscina", "escopolamina"),
    "cafeina": ("cafeina",),
    "clorfenamina": ("clorfenamina", "clorfeniramina"),
    "clotrimazol": ("clotrimazol",),
    "dextran": ("dextran",),
    "dextrometorfano": ("dextrometorfano",),
    "diclofenaco": ("diclofenaco",),
    "dimenhidrinato": ("dimenhidrinato",),
    "dobesilato": ("dobesilato",),
    "fenilefrina": ("fenilefrina",),
    "fexofenadina": ("fexofenadina",),
    "guaifenesina": ("guaifenesina",),
    "hipromelosa": ("hipromelosa",),
    "ibuprofeno": ("ibuprofeno",),
    "lidocaina": ("lidocaina",),
    "loratadina": ("loratadina",),
    "naproxeno": ("naproxeno",),
    "paracetamol": ("paracetamol", "acetaminofen"),
    "pseudoefedrina": ("pseudoefedrina",),
    "simeticona": ("simeticona",),
    "terbinafina": ("terbinafina",),
}

# "¿Qué productos contienen paracetamol?" asks for the combinations themselves. The product
# noun is required: "efectos asociados al ibuprofeno" is a question about one medicine.
_ASKS_FOR_COMBINATIONS_RE = re.compile(
    r"\b(?:productos?|medicamentos?|presentacion(?:es)?) (?:\w+ ){0,2}"
    r"(?:contienen?|combinad[oa]s?|asociad[oa]s?)\b"
)


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z]+", plain))


def find_ingredients(text: str) -> frozenset[str]:
    normalized = f" {_normalize(text)} "
    return frozenset(
        ingredient
        for ingredient, aliases in _INGREDIENT_ALIASES.items()
        if any(f" {alias} " in normalized for alias in aliases)
    )


def _document_ingredients(document: Document) -> frozenset[str]:
    return find_ingredients(str(document.metadata.get("filename") or ""))


def isolate_requested_products(
    question: str,
    *branches: Sequence[tuple[Document, float]],
    resolved_query: str = "",
) -> tuple[ScoredDocuments, ...]:
    """Drop combination products that do not match the requested ingredients.

    `resolved_query` is the router's rewrite, which names medicines that a follow-up
    question only refers to. Every branch is judged against the candidates of all
    branches. When only combinations cover an ingredient, they are kept so the question
    stays answerable. Single-ingredient leaflets of other medicines are never dropped.
    """
    requested = find_ingredients(f"{question} {resolved_query}")
    if not requested or _ASKS_FOR_COMBINATIONS_RE.search(_normalize(question)):
        return tuple(list(branch) for branch in branches)

    exact_products = {
        ingredients
        for branch in branches
        for document, _ in branch
        if (ingredients := _document_ingredients(document)) and ingredients <= requested
    }

    def is_displaced(document: Document) -> bool:
        ingredients = _document_ingredients(document)
        if len(ingredients) < 2 or ingredients <= requested:
            return False
        shared = ingredients & requested
        return any(shared <= product for product in exact_products)

    return tuple(
        [(document, score) for document, score in branch if not is_displaced(document)]
        for branch in branches
    )
