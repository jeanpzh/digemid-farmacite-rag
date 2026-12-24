import asyncio

import pytest
from langchain_core.documents import Document

from app.services._multiquery_retriever import MultiqueryRetriever
from app.services.product_isolation import find_ingredients, isolate_requested_products

IBUPROFENO = "IBUPROFENO_TabletaRecubierta.pdf"
PARA_IBU = "Paracetamol 500mg Ibuprofeno 200mg Tableta recubierta.pdf"
PARA = "PARACETAMOL500_Tableta.pdf"
PARA_CAFE = "PARACETAMOL500_CAFEINA65_TABLETA.pdf"
PARA_AAS_CAFE = "PARACETAMOL250_AAS250_CAFEINA65_TabletaRecubierta.pdf"
DEXTRO_GUAI = "DEXTROMETORFANO_GUAIFENESINA_SolucionOral.pdf"
AAS = "ACIDO_ACETILSALICILICO500_TABLETA.pdf"
LEY = "Ley-29459.pdf"


def _branch(*filenames: str) -> list[tuple[Document, float]]:
    return [
        (Document(id=name, page_content="texto", metadata={"filename": name}), 0.1)
        for name in filenames
    ]


def _names(branch: list[tuple[Document, float]]) -> list[str]:
    return [document.metadata["filename"] for document, _ in branch]


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        (PARA_AAS_CAFE, {"paracetamol", "acido acetilsalicilico", "cafeina"}),
        ("NBUTILBROMURO10_PARACETAMOL500_TABLETA.pdf", {"butilbromuro", "paracetamol"}),
        ("DICLOFENACO_SODICO_Gel.pdf", {"diclofenaco"}),
        (LEY, set()),
    ],
)
def test_find_ingredients_reads_digemid_filenames(filename, expected):
    assert find_ingredients(filename) == expected


@pytest.mark.parametrize(
    ("question", "retrieved", "kept"),
    [
        ("intervalo de ibuprofeno 200 mg tableta", [PARA_IBU, IBUPROFENO], [IBUPROFENO]),
        ("dosis de acetaminofén", [PARA_CAFE, PARA], [PARA]),
        ("paracetamol con cafeína", [PARA_AAS_CAFE, PARA_CAFE, PARA], [PARA_CAFE, PARA]),
        ("¿puedo tomar paracetamol e ibuprofeno?", [PARA_IBU, PARA], [PARA_IBU, PARA]),
        # Only a combination covers the ingredient, so the question stays answerable.
        ("dosis de guaifenesina", [DEXTRO_GUAI], [DEXTRO_GUAI]),
        ("¿qué productos contienen paracetamol?", [PARA_CAFE, PARA], [PARA_CAFE, PARA]),
        # Words such as "asociados" or "contienen" do not make it a question about combinations.
        ("¿qué efectos adversos están asociados al ibuprofeno?", [PARA_IBU, IBUPROFENO], [IBUPROFENO]),
        ("¿qué excipientes contienen las tabletas de ibuprofeno?", [PARA_IBU, IBUPROFENO], [IBUPROFENO]),
        ("¿puedo tomar ibuprofeno en combinación con alcohol?", [PARA_IBU, IBUPROFENO], [IBUPROFENO]),
        # A combination without the requested ingredient goes; a single-ingredient leaflet stays.
        ("aspirina 500 mg si tengo úlcera", [PARA_IBU, AAS, IBUPROFENO], [AAS, IBUPROFENO]),
        ("dosis de ibuprofeno", [LEY, IBUPROFENO], [LEY, IBUPROFENO]),
        ("medicamento para el mareo", [PARA_CAFE, PARA], [PARA_CAFE, PARA]),
    ],
)
def test_isolation_drops_only_products_with_unrequested_ingredients(question, retrieved, kept):
    (branch,) = isolate_requested_products(question, _branch(*retrieved))
    assert _names(branch) == kept


def test_isolation_uses_the_exact_product_found_in_another_branch():
    vector, lexical = isolate_requested_products(
        "ibuprofeno 200 mg", _branch(PARA_IBU), _branch(IBUPROFENO)
    )
    assert _names(vector) == []
    assert _names(lexical) == [IBUPROFENO]


def test_follow_up_takes_the_medicine_from_the_resolved_query():
    (branch,) = isolate_requested_products(
        "¿y cada cuántas horas?",
        _branch(PARA_IBU, IBUPROFENO),
        resolved_query="intervalo entre dosis de ibuprofeno en productos combinados",
    )
    assert _names(branch) == [IBUPROFENO]


@pytest.mark.parametrize("mode", ["vector", "hybrid"])
def test_retriever_isolates_products_when_only_enrichment_knows_the_filename(mode):
    filenames = {"combo": PARA_IBU, "single": IBUPROFENO}

    class VectorRetriever:
        async def retrieve_with_scores(self, queries):
            return [
                (Document(id=key, page_content="ibuprofeno 200 mg", metadata={"doc_hash": key}), 0.2)
                for key in filenames
            ]

        async def enrich_documents(self, documents):
            for document in documents:
                document.metadata["filename"] = filenames[document.metadata["doc_hash"]]
            return documents

    class LexicalRetriever:
        async def retrieve_with_scores(self, queries):
            return _branch(PARA_IBU)

    retriever = MultiqueryRetriever(
        vector_retriever=VectorRetriever(),
        lexical_retriever=LexicalRetriever(),
        retrieval_mode=mode,
    )
    documents = asyncio.run(retriever.ainvoke("intervalo entre dosis de ibuprofeno 200 mg"))
    assert [document.metadata["filename"] for document in documents] == [IBUPROFENO]
