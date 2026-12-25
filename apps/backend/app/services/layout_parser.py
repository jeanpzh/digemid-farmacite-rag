"""Layout-aware PDF parser preserving dosing tables, headers, footnotes, and page provenance (#4)."""

from __future__ import annotations

from dataclasses import dataclass, field
import io
import logging
import re
from typing import Any, Literal

import pdfplumber

logger = logging.getLogger(__name__)

LAYOUT_PARSER_VERSION = "pdfplumber-layout-tables-v1"
PYPDF_PARSER_VERSION = "langchain-pypdf-recursive-1000-150"

_FOOTNOTE_LINE_RE = re.compile(r"^(?:\*+|†|‡|nota\s*:|observaci[oó]n\s*:|\(\*\))", re.IGNORECASE)
_HEADER_KEYWORD_RE = re.compile(
    r"\b(?:peso|edad|dosis|dosificacion|dosificación|frecuencia|volumen|cantidad|gotas|"
    r"clasificacion|clasificación|sistema|organo|órgano|organos|órganos|reaccion|reacción|"
    r"sustancia|efecto|descripcion|descripción|equivalente|intervalo|maxima|máxima)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ExtractedTable:
    page: int  # 0-based page index
    table_index: int
    bbox: tuple[float, float, float, float]
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    footnotes: tuple[str, ...] = ()
    continued_from_page: int | None = None
    uncertain_extraction: bool = False


@dataclass(frozen=True)
class LayoutChunk:
    kind: Literal["prose", "table"]
    page: int  # 0-based
    text: str
    start_index: int
    table_index: int | None = None
    headers: tuple[str, ...] = ()
    row_start: int | None = None
    row_end: int | None = None
    footnotes: tuple[str, ...] = ()
    continued_from_page: int | None = None
    uncertain_extraction: bool = False


@dataclass(frozen=True)
class LayoutParseResult:
    total_pages: int
    chunks: list[LayoutChunk]
    tables: list[ExtractedTable]
    raw_text: str
    parser_version: str = LAYOUT_PARSER_VERSION
    parser_failures: int = 0
    prose_pages: int = 0
    table_pages: int = 0
    page_texts: list[str] = field(default_factory=list)


def _clean_cell(value: str | None) -> str:
    if value is None:
        return ""
    cleaned = re.sub(r"\s+", " ", str(value)).strip()
    # Escape pipes so Markdown table rendering stays well-formed.
    return cleaned.replace("|", "/")


def _is_header_like_row(row: list[str]) -> bool:
    joined = " ".join(row).lower()
    if not joined.strip():
        return False
    # Header cells are short column labels, not multi-clause clinical sentences.
    if any(len(cell) > 50 for cell in row):
        return False
    # Rows containing explicit numeric dose ranges like "5 - 7,6 kg" or "60 mg" are data rows, not headers.
    if re.search(r"\b\d+(?:[.,]\d+)?\s*(?:kg|mg|ml|g|meses|años|gotas)\b", joined):
        return False
    return bool(_HEADER_KEYWORD_RE.search(joined))


_MEASUREMENT_RE = re.compile(r"\d\s*(?:kg|mg|mcg|ml|g|meses|años|gotas)\b", re.IGNORECASE)


def _is_new_measured_row(previous: list[str], current: list[str]) -> bool:
    """Tell a dosing row beside a merged cell from the wrapped lines of the row above.

    Two or more columns that already hold a complete measurement and receive another one
    ("5 kg | 2 ml" then "10 kg | 4 ml") are separate doses, and must never be joined.
    """
    repeated = sum(
        bool(_MEASUREMENT_RE.search(prev) and _MEASUREMENT_RE.search(cur)) and prev.count("(") == prev.count(")")
        for prev, cur in zip(previous, current)
    )
    return repeated >= 2


def _coalesce_merged_subrows(raw_rows: list[list[str | None]]) -> list[list[str]]:
    """Collapse pdfplumber sub-rows that belong to the same vertically merged logical row.

    pdfplumber uses ``None`` when a cell has no top border (it is merged with the cell
    above). Standard vertically-merged category tables (e.g. MedDRA organ class in col 0)
    have ``None`` only in column 0 while columns 1..N start a fresh row with all non-None
    cells. Line-split PDF tables (where Word exports wrapped lines without horizontal
    rules) have ``None`` in non-first columns (``raw_row[1:]``) — those sub-rows belong to
    the same logical row and are joined per column.
    """
    non_empty_raw = [r for r in raw_rows if r]
    if not non_empty_raw:
        return []

    max_cols = max(len(r) for r in non_empty_raw)
    padded_raw: list[list[str | None]] = [
        list(r) + [None] * (max_cols - len(r)) for r in non_empty_raw
    ]

    # Identify columns that have at least one non-empty text value across the table.
    active_cols = [
        c_idx
        for c_idx in range(max_cols)
        if any(_clean_cell(row[c_idx]) for row in padded_raw)
    ]
    if not active_cols:
        return []

    logical_rows: list[list[str]] = []
    cur_has_line_splits = False

    for raw in padded_raw:
        active_raw = [raw[c] for c in active_cols]
        cleaned = [_clean_cell(val) for val in active_raw]
        has_tail_none = any(val is None for val in active_raw[1:])
        col0_none_mid_split = (
            bool(logical_rows)
            and cur_has_line_splits
            and active_raw[0] is None
            and any(
                not logical_rows[-1][idx] and bool(cleaned[idx])
                for idx in range(1, len(active_cols))
            )
        )

        if logical_rows and (has_tail_none or col0_none_mid_split):
            cur = logical_rows[-1]
            if _is_new_measured_row(cur, cleaned):
                # Cells without a top border are merged with the row above, so they keep its value.
                logical_rows.append([cur[i] if raw_cell is None else cleaned[i] for i, raw_cell in enumerate(active_raw)])
                cur_has_line_splits = False
                continue
            for idx, piece in enumerate(cleaned):
                if piece:
                    cur[idx] = f"{cur[idx]} {piece}".strip() if cur[idx] else piece
            cur_has_line_splits = True
        else:
            if any(cleaned):
                logical_rows.append(cleaned)
                cur_has_line_splits = False

    return [row for row in logical_rows if any(row)]


def normalize_table_matrix(
    raw_rows: list[list[str | None]],
    *,
    previous_headers: tuple[str, ...] | None = None,
) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...], bool, bool]:
    """Clean raw pdfplumber table rows into (headers, data_rows, continued, uncertain).

    Returns empty headers/rows when the extracted structure is actually a 1-column
    callout box or decorative border rather than a true multi-column table.
    """
    compact = _coalesce_merged_subrows(raw_rows)
    if len(compact) < 2:
        return (), (), False, False

    col_count = len(compact[0])
    # Real tables must have at least 2 populated columns (filters out 1-col warning boxes).
    if col_count < 2:
        return (), (), False, False

    # Detect multi-page continuation when col_count matches previous page's table and row 0 is data.
    continued = False
    if (
        previous_headers is not None
        and len(previous_headers) == col_count
        and not _is_header_like_row(compact[0])
    ):
        headers = list(previous_headers)
        data_start = 0
        continued = True
    elif not _is_header_like_row(compact[0]) and any(len(c) > 50 for c in compact[0]):
        # Headerless table (e.g. MedDRA adverse-reaction grid whose row 0 is already data).
        headers = [f"Columna {c_idx + 1}" for c_idx in range(col_count)]
        data_start = 0
    else:
        headers = list(compact[0])
        data_start = 1
        # Handle split 2-line headers (e.g., row 0 has column 0, row 1 fills missing header cells).
        if (
            data_start < len(compact)
            and any(not h for h in headers)
            and _is_header_like_row(compact[data_start])
        ):
            for c_idx in range(col_count):
                if compact[data_start][c_idx]:
                    headers[c_idx] = f"{headers[c_idx]} {compact[data_start][c_idx]}".strip()
            data_start += 1

    # Ensure every header has a stable non-empty name.
    uncertain = False
    for c_idx in range(col_count):
        if not headers[c_idx]:
            headers[c_idx] = f"Columna {c_idx + 1}"
            uncertain = True

    # Propagate vertically merged category cells in column 0 (common in MedDRA & dosing tables).
    normalized_data: list[tuple[str, ...]] = []
    last_col0 = ""
    for row in compact[data_start:]:
        if not any(row):
            continue
        if row[0]:
            last_col0 = row[0]
        elif last_col0 and any(row[1:]):
            row = [last_col0, *row[1:]]
        # Flag sparse rows with >50% empty cells as uncertain for review visibility.
        empty_ratio = sum(1 for cell in row if not cell) / col_count
        if empty_ratio > 0.5:
            uncertain = True
        normalized_data.append(tuple(row))

    if not normalized_data:
        return (), (), False, False

    return tuple(headers), tuple(normalized_data), continued, uncertain


def serialize_table_chunk(
    headers: tuple[str, ...],
    rows: tuple[tuple[str, ...], ...],
    *,
    page_1based: int,
    footnotes: tuple[str, ...] = (),
    continued_from_page_1based: int | None = None,
) -> str:
    """Serialize table rows with governing headers + footnotes into retrieval-friendly Markdown."""
    lines: list[str] = []
    if continued_from_page_1based is not None:
        lines.append(
            f"[Tabla (continuación desde pág. {continued_from_page_1based}, pág. {page_1based})]"
        )
    else:
        lines.append(f"[Tabla (pág. {page_1based})]")

    lines.append("| " + " | ".join(headers) + " |")
    lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")

    if footnotes:
        lines.append("Notas de tabla: " + " ".join(footnotes))
    return "\n".join(lines)


def split_table_into_chunks(
    table: ExtractedTable,
    *,
    max_chunk_chars: int = 1_100,
) -> list[LayoutChunk]:
    """Emit small tables atomically; split oversized tables by row groups repeating headers & footnotes."""
    full_text = serialize_table_chunk(
        table.headers,
        table.rows,
        page_1based=table.page + 1,
        footnotes=table.footnotes,
        continued_from_page_1based=(
            table.continued_from_page + 1 if table.continued_from_page is not None else None
        ),
    )
    if len(full_text) <= max_chunk_chars or len(table.rows) <= 1:
        return [
            LayoutChunk(
                kind="table",
                page=table.page,
                text=full_text,
                start_index=0,
                table_index=table.table_index,
                headers=table.headers,
                row_start=0,
                row_end=len(table.rows) - 1,
                footnotes=table.footnotes,
                continued_from_page=table.continued_from_page,
                uncertain_extraction=table.uncertain_extraction,
            )
        ]

    chunks: list[LayoutChunk] = []
    group: list[tuple[str, ...]] = []
    group_start = 0

    for row_idx, row in enumerate(table.rows):
        candidate_group = [*group, row]
        candidate_text = serialize_table_chunk(
            table.headers,
            tuple(candidate_group),
            page_1based=table.page + 1,
            footnotes=table.footnotes,
            continued_from_page_1based=(
                table.continued_from_page + 1 if table.continued_from_page is not None else None
            ),
        )
        if group and len(candidate_text) > max_chunk_chars:
            chunks.append(
                LayoutChunk(
                    kind="table",
                    page=table.page,
                    text=serialize_table_chunk(
                        table.headers,
                        tuple(group),
                        page_1based=table.page + 1,
                        footnotes=table.footnotes,
                        continued_from_page_1based=(
                            table.continued_from_page + 1
                            if table.continued_from_page is not None
                            else None
                        ),
                    ),
                    start_index=group_start,
                    table_index=table.table_index,
                    headers=table.headers,
                    row_start=group_start,
                    row_end=row_idx - 1,
                    footnotes=table.footnotes,
                    continued_from_page=table.continued_from_page,
                    uncertain_extraction=table.uncertain_extraction,
                )
            )
            group = [row]
            group_start = row_idx
        else:
            group = candidate_group

    if group:
        chunks.append(
            LayoutChunk(
                kind="table",
                page=table.page,
                text=serialize_table_chunk(
                    table.headers,
                    tuple(group),
                    page_1based=table.page + 1,
                    footnotes=table.footnotes,
                    continued_from_page_1based=(
                        table.continued_from_page + 1
                        if table.continued_from_page is not None
                        else None
                    ),
                ),
                start_index=group_start,
                table_index=table.table_index,
                headers=table.headers,
                row_start=group_start,
                row_end=len(table.rows) - 1,
                footnotes=table.footnotes,
                continued_from_page=table.continued_from_page,
                uncertain_extraction=table.uncertain_extraction,
            )
        )
    return chunks


def _extract_footnotes_below(page: Any, bbox: tuple[float, float, float, float]) -> tuple[str, ...]:
    """Capture immediate footnote lines within ~70pt below a table bounding box."""
    _, _, _, bottom = bbox
    band_top = bottom
    band_bottom = min(float(page.height), bottom + 72.0)
    if band_bottom <= band_top + 2:
        return ()
    try:
        cropped = page.crop((0, band_top, float(page.width), band_bottom))
        text = cropped.extract_text() or ""
    except Exception:
        return ()

    notes: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if _FOOTNOTE_LINE_RE.match(line):
            notes.append(line)
        elif notes and line and len(notes[-1]) < 240:
            notes[-1] = f"{notes[-1]} {line}"
        elif notes:
            break
    return tuple(notes[:3])


def _extract_prose_outside_tables(
    page: Any,
    table_bboxes: list[tuple[float, float, float, float]],
) -> str:
    if not table_bboxes:
        return (page.extract_text() or "").strip()

    def _outside_tables(obj: dict[str, Any]) -> bool:
        if obj.get("object_type") != "char":
            return True
        cx = (float(obj["x0"]) + float(obj["x1"])) / 2.0
        cy = (float(obj["top"]) + float(obj["bottom"])) / 2.0
        for x0, top, x1, bottom in table_bboxes:
            if x0 - 1.0 <= cx <= x1 + 1.0 and top - 1.0 <= cy <= bottom + 1.0:
                return False
        return True

    try:
        filtered = page.filter(_outside_tables)
        return (filtered.extract_text() or "").strip()
    except Exception:
        return (page.extract_text() or "").strip()


def _split_prose_text(
    text: str,
    *,
    page: int,
    chunk_size: int = 1_000,
    chunk_overlap: int = 150,
) -> list[LayoutChunk]:
    if not text.strip():
        return []
    from langchain_core.documents import Document
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    splitter = RecursiveCharacterTextSplitter(
        separators=["\n\n", "\n", " ", ""],
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        add_start_index=True,
        strip_whitespace=True,
    )
    docs = splitter.split_documents([Document(page_content=text, metadata={"page": page})])
    return [
        LayoutChunk(
            kind="prose",
            page=page,
            text=doc.page_content,
            start_index=int(doc.metadata.get("start_index", 0)),
        )
        for doc in docs
        if doc.page_content.strip()
    ]


def parse_pdf_with_layout(
    contents: bytes,
    *,
    prose_chunk_size: int = 1_000,
    prose_chunk_overlap: int = 150,
    table_max_chunk_chars: int = 1_100,
) -> LayoutParseResult:
    """Parse PDF bytes into layout-aware prose and atomic/row-grouped table chunks."""
    all_chunks: list[LayoutChunk] = []
    all_tables: list[ExtractedTable] = []
    page_texts: list[str] = []
    parser_failures = 0
    prose_pages = 0
    table_pages = 0

    prev_page_last_table: ExtractedTable | None = None

    with pdfplumber.open(io.BytesIO(contents)) as pdf:
        total_pages = len(pdf.pages)
        for page_idx, page in enumerate(pdf.pages):
            try:
                raw_tables = page.find_tables() or []
            except Exception as exc:
                logger.warning("Table detection failed on page %d (%s)", page_idx + 1, exc)
                raw_tables = []
                parser_failures += 1

            page_tables: list[ExtractedTable] = []
            accepted_bboxes: list[tuple[float, float, float, float]] = []

            for tbl_idx, found_table in enumerate(raw_tables):
                try:
                    matrix = found_table.extract() or []
                except Exception:
                    parser_failures += 1
                    continue

                prev_headers = (
                    prev_page_last_table.headers
                    if (
                        tbl_idx == 0
                        and prev_page_last_table is not None
                        and prev_page_last_table.page == page_idx - 1
                        and float(found_table.bbox[1]) < float(page.height) * 0.25
                    )
                    else None
                )
                headers, data_rows, continued, uncertain = normalize_table_matrix(
                    matrix,
                    previous_headers=prev_headers,
                )
                if not headers or not data_rows:
                    continue

                bbox = tuple(float(v) for v in found_table.bbox)
                footnotes = _extract_footnotes_below(page, bbox)  # type: ignore[arg-type]
                extracted = ExtractedTable(
                    page=page_idx,
                    table_index=tbl_idx,
                    bbox=bbox,  # type: ignore[arg-type]
                    headers=headers,
                    rows=data_rows,
                    footnotes=footnotes,
                    continued_from_page=prev_page_last_table.page if continued and prev_page_last_table else None,
                    uncertain_extraction=uncertain,
                )
                page_tables.append(extracted)
                accepted_bboxes.append(bbox)  # type: ignore[arg-type]

            prose_text = _extract_prose_outside_tables(page, accepted_bboxes)
            prose_chunks = _split_prose_text(
                prose_text,
                page=page_idx,
                chunk_size=prose_chunk_size,
                chunk_overlap=prose_chunk_overlap,
            )
            table_chunks: list[LayoutChunk] = []
            for tbl in page_tables:
                table_chunks.extend(
                    split_table_into_chunks(tbl, max_chunk_chars=table_max_chunk_chars)
                )

            all_tables.extend(page_tables)
            all_chunks.extend(prose_chunks)
            all_chunks.extend(table_chunks)

            if page_tables:
                table_pages += 1
                prev_page_last_table = page_tables[-1]
            else:
                prose_pages += 1
                prev_page_last_table = None

            combined_page_parts = [p for p in (prose_text, *(c.text for c in table_chunks)) if p]
            page_texts.append("\n\n".join(combined_page_parts))

    return LayoutParseResult(
        total_pages=total_pages,
        chunks=all_chunks,
        tables=all_tables,
        raw_text="\n\n".join(p for p in page_texts if p),
        parser_version=LAYOUT_PARSER_VERSION,
        parser_failures=parser_failures,
        prose_pages=prose_pages,
        table_pages=table_pages,
        page_texts=page_texts,
    )
