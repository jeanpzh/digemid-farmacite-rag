"""End-to-end live MCP stdio benchmark: protocol checks and direct vs routed agent eval (#9)."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
import json
import logging
import os
from pathlib import Path
import re
import sys
import time
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from sqlalchemy import text

from app.db import engine
from app.infraestructure.llm import create_model
from app.services.medicine_card_store import normalize_text
from app.settings import settings

AGENT_BENCHMARK_CASES: list[dict[str, Any]] = [
    {
        "case_id": "mcp-paracetamol-500-max-dose",
        "question": "Según el inserto oficial DIGEMID de Paracetamol 500 mg Tableta, ¿cuál es la dosis máxima diaria en adultos y en qué archivo y página aparece?",
        "expected_filename": "PARACETAMOL500_Tableta.pdf",
        "expected_pages": [1, 10],
        "required_fact_groups": [("3 g", "3g", "3 gramos", "6 tabletas")],
    },
    {
        "case_id": "mcp-paracetamol-100-pediatric",
        "question": "Según el documento oficial DIGEMID de Paracetamol 100 mg/ml Solución Oral, ¿cuál es la dosis diaria recomendada en mg/kg/día para niños y en qué archivo y página aparece?",
        "expected_filename": "PARACETAMOL100_SolucionOral.pdf",
        "expected_pages": [1],
        "required_fact_groups": [("60 mg/kg",)],
    },
    {
        "case_id": "mcp-ibuprofeno-susp-pediatric",
        "question": "Según el inserto oficial DIGEMID de Ibuprofeno Suspensión Oral, ¿cuál es la dosis diaria en mg/kg para niños de 3 meses a 12 años y en qué archivo y página está?",
        "expected_filename": "IBUPROFENO_SuspOral.pdf",
        "expected_pages": [1],
        "required_fact_groups": [("20",), ("30",), ("mg/kg",)],
    },
    {
        "case_id": "mcp-diclofenaco-sodico-gel",
        "question": "Según el inserto oficial DIGEMID de Diclofenaco Sódico Gel, ¿cuál es la dosis máxima diaria total en gramos de gel y mg, y en qué archivo y página figura?",
        "expected_filename": "DICLOFENACO_SODICO_Gel.pdf",
        "expected_pages": [1, 9],
        "required_fact_groups": [("16 g", "16 gramos"), ("160 mg",)],
    },
    {
        "case_id": "mcp-dimenhidrinato-50-contra",
        "question": "Según el inserto oficial DIGEMID de Dimenhidrinato 50 mg Tableta, ¿qué enfermedad metabólica rara está contraindicada (además de hipersensibilidad) y en qué archivo y página figura?",
        "expected_filename": "Dimenhidrinato 50mg Tableta.pdf",
        "expected_pages": [1],
        "required_fact_groups": [("porfiria",)],
    },
    {
        "case_id": "mcp-ambroxol-30-age-limit",
        "question": "Según el inserto oficial DIGEMID de Ambroxol 30 mg, ¿en qué edad mínima de niños está contraindicado y en qué archivo y página figura?",
        "expected_filename": "AMBROXOL 30.pdf",
        "expected_pages": [1],
        "required_fact_groups": [("2 años", "menores de 2")],
    },
]


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


def _extract_mcp_json(call_result: Any) -> dict[str, Any]:
    sc = getattr(call_result, "structured_content", None) or getattr(call_result, "structuredContent", None)
    if sc is not None:
        if isinstance(sc, dict) and "result" in sc and isinstance(sc["result"], dict):
            return sc["result"]
        if isinstance(sc, dict):
            return sc
    for item in getattr(call_result, "content", []) or []:
        txt = getattr(item, "text", None)
        if txt:
            return json.loads(txt)
    return {}


async def _ask_llm(model: Any, prompt: str) -> str:
    msg = await model.ainvoke(prompt)
    return str(getattr(msg, "content", msg)).strip()


def _score_answer(answer: str, case: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_text(answer)
    expected_file = normalize_text(case["expected_filename"]) in normalized
    return {
        "case_id": case["case_id"],
        "fact_ok": all(
            any(re.search(rf"\b{re.escape(normalize_text(fact))}\b", normalized) for fact in alternatives)
            for alternatives in case["required_fact_groups"]
        ),
        "evidence_file_ok": expected_file,
        "correct_page_cited": expected_file and any(
            re.search(rf"\b(?:pag\.|pagina|p\.|page)\s*{page}\b", normalized)
            for page in case["expected_pages"]
        ),
    }


def _quality_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    return {
        "n": n,
        "exact_fact_rate": round(sum(row["fact_ok"] for row in rows) / n, 4),
        "evidence_coverage": round(sum(row["evidence_file_ok"] for row in rows) / n, 4),
        "correct_page_citation_rate": round(sum(row["correct_page_cited"] for row in rows) / n, 4),
    }


async def run_mcp_benchmark() -> dict[str, Any]:
    backend_dir = Path(__file__).resolve().parents[2]
    db_engine = engine()
    model = create_model()
    modes = ("direct", "routed")

    with db_engine.connect() as conn:
        non_published_hashes = set(
            conn.execute(
                text(
                    """
                    SELECT doc_hash
                    FROM rag.documents
                    WHERE collection = :collection
                      AND publication <> 'published'
                    """
                ),
                {"collection": settings.vector_collection},
            ).scalars().all()
        )

    no_tool_rows: list[dict[str, Any]] = []
    mode_rows: dict[str, list[dict[str, Any]]] = {mode: [] for mode in modes}
    async with AsyncExitStack() as stack:
        sessions: dict[str, ClientSession] = {}
        for mode in modes:
            server_params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "app.mcp_server", "--transport", "stdio"],
                cwd=str(backend_dir),
                env={**os.environ, "MCP_QUERY_ROUTING": mode},
            )
            read_stream, write_stream = await stack.enter_async_context(stdio_client(server_params))
            sessions[mode] = await stack.enter_async_context(ClientSession(read_stream, write_stream))
            await sessions[mode].initialize()

        session = sessions["direct"]
        # 1. Tool discovery check
        tools_res = await session.list_tools()
        tool_names = sorted(t.name for t in tools_res.tools)
        all_read_only = all(
            bool(t.annotations and t.annotations.read_only_hint) for t in tools_res.tools
        )

        # 2. Contract checks over live stdio MCP transport
        invalid_empty = _extract_mcp_json(
            await session.call_tool("search_digemid", {"query": "", "limit": 5})
        )
        invalid_long = _extract_mcp_json(
            await session.call_tool("search_digemid", {"query": "x" * 520, "limit": 5})
        )
        no_results = _extract_mcp_json(
            await session.call_tool(
                "search_digemid", {"query": "receta de ceviche peruano con camote", "limit": 5}
            )
        )
        sources_payload = _extract_mcp_json(
            await session.call_tool("list_published_sources", {"limit": 50})
        )
        card_payload = _extract_mcp_json(
            await session.call_tool("get_medicine_card", {"query": "paracetamol 500 mg tableta"})
        )

        listed_hashes = {s["document_version"] for s in sources_payload.get("sources", [])}
        staged_or_archived_leaked = len(listed_hashes & non_published_hashes)

        # Warm the routed server with the same search used by the direct contract check.
        await sessions["routed"].call_tool(
            "search_digemid", {"query": "receta de ceviche peruano con camote", "limit": 5}
        )

        for case in AGENT_BENCHMARK_CASES:
            q = case["question"]
            no_tool_ans = await _ask_llm(
                model,
                "Responde brevemente esta pregunta regulatoria peruana (DIGEMID) e indica "
                "el nombre exacto del archivo PDF oficial y número de página si lo conoces "
                f"con certeza:\n{q}",
            )
            no_tool_rows.append(_score_answer(no_tool_ans, case))

            for mode, session in sessions.items():
                started = time.perf_counter()
                call_result = await session.call_tool("search_digemid", {"query": q, "limit": 5})
                call_ms = round((time.perf_counter() - started) * 1000.0, 1)
                tool_res = _extract_mcp_json(call_result)
                evidence_hit = any(
                    result.get("filename") == case["expected_filename"]
                    and result.get("page") in case["expected_pages"]
                    for result in tool_res.get("results", [])
                )
                tool_context = json.dumps(tool_res, ensure_ascii=False)
                answer = await _ask_llm(
                    model,
                    "Responde la pregunta usando ÚNICAMENTE la salida de la herramienta MCP search_digemid. "
                    "Incluye obligatoriamente el nombre exacto del archivo PDF (`filename`) y el número de página (`página N`) "
                    "para cada hecho clínico.\n\n"
                    f"Pregunta: {q}\n\nSalida de search_digemid:\n{tool_context}",
                )
                mode_rows[mode].append(
                    {
                        **_score_answer(answer, case),
                        "expected_page_retrieved": evidence_hit,
                        "mcp_tool_status": tool_res.get("status"),
                        "mcp_tool_ms": call_ms,
                        "mcp_payload_bytes": tool_res.get("payload_bytes"),
                    }
                )

    mode_metrics = {}
    for mode, rows in mode_rows.items():
        successful = [row for row in rows if row["mcp_tool_status"] == "ok"]
        latencies = [row["mcp_tool_ms"] for row in rows]
        mode_metrics[mode] = {
            **_quality_metrics(rows),
            "expected_page_retrieval_rate": round(sum(row["expected_page_retrieved"] for row in rows) / len(rows), 4),
            "mcp_call_success_rate": round(len(successful) / len(rows), 4),
            "p50_tool_ms": _percentile(latencies, 50),
            "p95_tool_ms": _percentile(latencies, 95),
            "p95_payload_bytes": _percentile([float(row["mcp_payload_bytes"] or 0) for row in successful], 95),
            "details": rows,
        }

    report = {
        "transport": "stdio",
        "tools_discovered": tool_names,
        "all_tools_read_only": all_read_only,
        "contract_checks": {
            "empty_query_status": invalid_empty.get("status"),
            "oversized_query_status": invalid_long.get("status"),
            "no_results_status": no_results.get("status"),
            "published_sources_returned": sources_payload.get("total_returned"),
            "staged_or_archived_leaked": staged_or_archived_leaked,
            "medicine_card_tool_status": card_payload.get("status"),
        },
        "agent_without_tool": _quality_metrics(no_tool_rows),
        "agent_with_digemid_mcp": mode_metrics,
    }
    print("\n=== DIGEMID MCP Server End-to-End Benchmark ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run_mcp_benchmark())


if __name__ == "__main__":
    main()
