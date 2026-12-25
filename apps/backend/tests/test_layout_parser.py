"""Unit tests for layout-aware PDF table parsing and chunk provenance (#4)."""

from app.services.langchain_indexer import make_layout_chunk_documents
from app.services.layout_parser import (
    LAYOUT_PARSER_VERSION,
    ExtractedTable,
    LayoutChunk,
    LayoutParseResult,
    normalize_table_matrix,
    split_table_into_chunks,
)


def test_normalize_table_matrix_filters_single_column_callout_boxes():
    callout = [
        ["Lea todo el inserto detenidamente antes de empezar a usar este medicamento."],
        ["Siga exactamente las instrucciones de administración."],
    ]
    headers, rows, continued, uncertain = normalize_table_matrix(callout)
    assert headers == ()
    assert rows == ()
    assert continued is False
    assert uncertain is False


def test_normalize_table_matrix_propagates_merged_cells_and_multipage_headers():
    page1_raw = [
        ["Clasificación por órganos", "Frecuencia", "Reacción adversa"],
        ["Trastornos del sistema inmune", "Raras", "Reacciones de hipersensibilidad"],
        [None, "No conocidas", "Choque anafiláctico y angioedema"],
    ]
    headers1, rows1, cont1, _ = normalize_table_matrix(page1_raw)
    assert headers1 == ("Clasificación por órganos", "Frecuencia", "Reacción adversa")
    assert cont1 is False
    assert rows1[1] == (
        "Trastornos del sistema inmune",
        "No conocidas",
        "Choque anafiláctico y angioedema",
    )

    # Page 2 continues the same 3-column table without repeating the header row.
    page2_raw = [
        ["Trastornos respiratorios", "Raras", "Sequedad de garganta"],
        ["Trastornos de la piel", "Raras", "Exantema, urticaria"],
    ]
    headers2, rows2, cont2, _ = normalize_table_matrix(page2_raw, previous_headers=headers1)
    assert cont2 is True
    assert headers2 == headers1
    assert len(rows2) == 2
    assert rows2[0][2] == "Sequedad de garganta"


def test_split_table_into_chunks_repeats_headers_and_footnotes_on_row_groups():
    table = ExtractedTable(
        page=0,
        table_index=0,
        bbox=(0.0, 0.0, 500.0, 400.0),
        headers=("Peso corporal / Edad", "Frecuencia", "Dosificación", "Dosis máxima al día"),
        rows=tuple(
            (
                f"{5 + i * 3} - {7 + i * 3} kg ({i + 1} años)*",
                "3 a 4 veces al día",
                f"{50 + i * 25} mg ({2.5 + i * 1.25:.1f} ml) por toma",
                f"{150 + i * 75} mg de ibuprofeno/día según peso corporal pediátrico",
            )
            for i in range(10)
        ),
        footnotes=("* Consultar con un médico en menores de 3 años.",),
    )

    chunks = split_table_into_chunks(table, max_chunk_chars=550)

    assert len(chunks) >= 2
    for chunk in chunks:
        assert chunk.kind == "table"
        assert "| Peso corporal / Edad | Frecuencia | Dosificación | Dosis máxima al día |" in chunk.text
        assert "Notas de tabla: * Consultar con un médico en menores de 3 años." in chunk.text
        assert chunk.row_start is not None and chunk.row_end is not None


def test_make_layout_chunk_documents_preserves_table_metadata_and_parser_version():
    parsed = LayoutParseResult(
        total_pages=2,
        chunks=[
            LayoutChunk(
                kind="table",
                page=1,
                text="[Tabla (continuación desde pág. 1, pág. 2)]\n| Peso | Dosis |\n| --- | --- |\n| 10 kg | 100 mg |",
                start_index=0,
                table_index=0,
                headers=("Peso", "Dosis"),
                row_start=0,
                row_end=0,
                footnotes=("* Nota clínica",),
                continued_from_page=0,
            )
        ],
        tables=[],
        raw_text="raw",
        parser_version=LAYOUT_PARSER_VERSION,
    )

    docs = make_layout_chunk_documents(
        parsed,
        collection="digemid",
        doc_hash="hash-abc",
        filename="IBUPROFENO_SuspOral.pdf",
        source_url="https://example.test/ibu.pdf",
    )

    assert len(docs) == 1
    meta = docs[0].metadata
    assert docs[0].id == meta["chunk_id"]
    assert meta["chunk_type"] == "table"
    assert meta["parser_version"] == LAYOUT_PARSER_VERSION
    assert meta["page"] == 1
    assert meta["page_label"] == "2"
    assert meta["continued_from_page"] == 1
    assert meta["table_headers"] == ["Peso", "Dosis"]
    assert meta["has_footnote"] is True


def test_normalize_table_matrix_coalesces_line_split_subrows_and_split_headers():
    # Matches Word-exported DIGEMID tables (e.g. AMBROXOL 30.pdf p.3-p.4) where
    # vertically merged cells emit None in non-first columns across wrapped lines.
    raw_page3 = [
        ["Clasificación de órganos", "", ""],
        [None, "Frecuencia", "Reacción adversa"],
        ["del sistema", None, None],
        [None, "", ""],
        ["Trastornos de la piel y del", "", "Exantema, urticaria"],
        [None, "Raras", None],
        ["tejido subcutáneo", None, ""],
        [None, "", None],
    ]
    headers, rows, cont, _ = normalize_table_matrix(raw_page3)
    assert cont is False
    assert headers == ("Clasificación de órganos del sistema", "Frecuencia", "Reacción adversa")
    assert rows == (
        ("Trastornos de la piel y del tejido subcutáneo", "Raras", "Exantema, urticaria"),
    )


def test_normalize_table_matrix_preserves_headerless_meddra_first_row():
    raw_headerless = [
        [
            "Trastornos del sistema inmunológico",
            "Poco frecuentes",
            "Reacciones de hipersensibilidad tales como urticaria, prurito y angioedema.",
        ],
        [None, "Muy raras", "Reacciones graves de hipersensibilidad generalizada y anafilaxis."],
    ]
    headers, rows, cont, _ = normalize_table_matrix(raw_headerless)
    assert cont is False
    assert headers == ("Columna 1", "Columna 2", "Columna 3")
    assert len(rows) == 2
    assert rows[0][0] == "Trastornos del sistema inmunológico"
    assert rows[1][0] == "Trastornos del sistema inmunológico"


def test_normalize_table_matrix_keeps_doses_beside_a_merged_cell_apart():
    raw = [
        ["Peso", "Dosis por toma", "Frecuencia"],
        ["5 kg", "2 ml", "Cada 6 horas"],
        ["10 kg", "4 ml", None],
        ["20 kg", "8 ml", None],
    ]
    _, rows, _, _ = normalize_table_matrix(raw)
    assert rows == (
        ("5 kg", "2 ml", "Cada 6 horas"),
        ("10 kg", "4 ml", "Cada 6 horas"),
        ("20 kg", "8 ml", "Cada 6 horas"),
    )
