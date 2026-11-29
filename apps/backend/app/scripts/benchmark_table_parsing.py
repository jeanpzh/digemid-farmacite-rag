"""Benchmark PyPDFLoader flat splitting vs. pdfplumber layout-aware table parsing (#4)."""

from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Any

from langchain_community.document_loaders import PyPDFLoader
from sqlalchemy import text
from supabase import create_client

from app.db import engine
from app.services.langchain_indexer import (
    make_chunk_documents,
    make_layout_chunk_documents,
)
from app.services.layout_parser import (
    LAYOUT_PARSER_VERSION,
    PYPDF_PARSER_VERSION,
    parse_pdf_with_layout,
)

DEFAULT_TABLE_BENCHMARK_PATH = (
    Path(__file__).resolve().parents[2]
    / "evals"
    / "digemid_table_parsing_benchmark.json"
)


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").lower()).strip()


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


def _evaluate_chunks_against_case(chunks: list[Any], case: dict[str, Any]) -> dict[str, bool]:
    target_page_0 = int(case["page"]) - 1
    page_chunks = [c for c in chunks if int(c.metadata.get("page", -1)) == target_page_0]
    req_headers = [_norm(h) for h in case.get("required_headers", [])]
    req_cells = [_norm(c) for c in case.get("required_row_cells", [])]

    # Cell match: every required row cell appears in at least one single chunk on the exact page.
    cell_intact = False
    header_cell_associated = False
    structured_row_preserved = False

    for chunk in page_chunks:
        text_norm = _norm(chunk.page_content)
        has_all_cells = all(cell in text_norm for cell in req_cells)
        if has_all_cells:
            cell_intact = True
            has_all_headers = all(h in text_norm for h in req_headers)
            if has_all_headers:
                header_cell_associated = True
                if not req_headers:
                    structured_row_preserved = True
                else:
                    # Check whether at least one markdown table row keeps the cells together on one row.
                    for line in chunk.page_content.splitlines():
                        line_norm = _norm(line)
                        if line.startswith("|") and all(cell in line_norm for cell in req_cells):
                            structured_row_preserved = True
                            break

    return {
        "cell_intact": cell_intact,
        "header_cell_associated": header_cell_associated,
        "structured_row_preserved": structured_row_preserved,
    }


def _parse_pypdf(contents: bytes, filename: str, doc_hash: str) -> tuple[list[Any], float, int]:
    t0 = time.perf_counter()
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(contents)
        tmp.flush()
        pages = PyPDFLoader(tmp.name).load()
    chunks = make_chunk_documents(
        pages,
        collection="eval_pypdf",
        doc_hash=doc_hash,
        filename=filename,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return chunks, elapsed_ms, len(pages)


def _parse_layout(contents: bytes, filename: str, doc_hash: str) -> tuple[list[Any], float, int, int, int]:
    t0 = time.perf_counter()
    parsed = parse_pdf_with_layout(contents)
    chunks = make_layout_chunk_documents(
        parsed,
        collection="eval_layout",
        doc_hash=doc_hash,
        filename=filename,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return chunks, elapsed_ms, parsed.total_pages, len(parsed.tables), parsed.parser_failures


def run_table_benchmark(
    *,
    dataset_path: Path = DEFAULT_TABLE_BENCHMARK_PATH,
) -> dict[str, Any]:
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    filenames = sorted({str(c["filename"]) for c in cases})

    db_engine = engine()
    with db_engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT filename, storage_key, doc_hash
                FROM rag.documents
                WHERE collection = 'digemid'
                  AND publication = 'published'
                  AND filename = ANY(CAST(:names AS text[]))
                """
            ),
            {"names": filenames},
        ).mappings().all()

    supabase_url = os.environ["SUPABASE_URL"]
    service_key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "documents")
    storage = create_client(supabase_url, service_key).storage.from_(bucket)

    pypdf_chunks_by_file: dict[str, list[Any]] = {}
    layout_chunks_by_file: dict[str, list[Any]] = {}
    pypdf_times: list[float] = []
    layout_times: list[float] = []
    pypdf_total_chunks = 0
    layout_total_chunks = 0
    total_pages = 0
    total_tables = 0
    total_failures = 0

    for row in rows:
        name = str(row["filename"])
        doc_hash = str(row["doc_hash"])
        raw = storage.download(str(row["storage_key"]))

        p_chunks, p_ms, p_pages = _parse_pypdf(raw, name, doc_hash)
        l_chunks, l_ms, l_pages, l_tables, l_fails = _parse_layout(raw, name, doc_hash)

        pypdf_chunks_by_file[name] = p_chunks
        layout_chunks_by_file[name] = l_chunks
        pypdf_times.append(p_ms)
        layout_times.append(l_ms)
        pypdf_total_chunks += len(p_chunks)
        layout_total_chunks += len(l_chunks)
        total_pages += l_pages
        total_tables += l_tables
        total_failures += l_fails

    def _summarize(mode: str, version: str, chunks_map: dict[str, list[Any]], times: list[float], total_chunks: int, failures: int):
        table_cases = [c for c in cases if c["slice"] != "prose_regression"]
        prose_cases = [c for c in cases if c["slice"] == "prose_regression"]

        table_results = [
            {"case_id": c["case_id"], "slice": c["slice"], **_evaluate_chunks_against_case(chunks_map.get(c["filename"], []), c)}
            for c in table_cases
        ]
        prose_results = [
            {"case_id": c["case_id"], "slice": c["slice"], **_evaluate_chunks_against_case(chunks_map.get(c["filename"], []), c)}
            for c in prose_cases
        ]

        n_t = len(table_results)
        n_p = len(prose_results)
        return {
            "mode": mode,
            "parser_version": version,
            "pdfs_evaluated": len(rows),
            "total_pages": total_pages,
            "chunks_per_page": round(total_chunks / total_pages, 2) if total_pages else 0.0,
            "table_cases_n": n_t,
            "cell_intact_accuracy": round(sum(r["cell_intact"] for r in table_results) / n_t, 4) if n_t else None,
            "header_to_cell_accuracy": round(sum(r["header_cell_associated"] for r in table_results) / n_t, 4) if n_t else None,
            "structured_row_accuracy": round(sum(r["structured_row_preserved"] for r in table_results) / n_t, 4) if n_t else None,
            "prose_regression_accuracy": round(sum(r["cell_intact"] for r in prose_results) / n_p, 4) if n_p else None,
            "p50_parse_ms_per_pdf": _percentile(times, 50),
            "p95_parse_ms_per_pdf": _percentile(times, 95),
            "parser_failures": failures,
            "cost_per_page_usd": 0.0,
            "table_case_details": table_results,
        }

    report = {
        "tables_extracted_total": total_tables,
        "pypdf": _summarize("pypdf", PYPDF_PARSER_VERSION, pypdf_chunks_by_file, pypdf_times, pypdf_total_chunks, 0),
        "layout": _summarize("layout", LAYOUT_PARSER_VERSION, layout_chunks_by_file, layout_times, layout_total_chunks, total_failures),
    }
    print("\n=== DIGEMID Layout-Aware Table Parsing Benchmark ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Benchmark PyPDF vs pdfplumber layout-aware table parsing.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_TABLE_BENCHMARK_PATH)
    args = parser.parse_args()
    run_table_benchmark(dataset_path=args.dataset)


if __name__ == "__main__":
    main()
