"""End-to-end live MCP stdio benchmark: protocol checks, parity, and no-tool vs MCP-tool agent eval (#9)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import sys
import time
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from sqlalchemy import text

from app.db import engine, vector_engine
from app.dependencies.chat import create_chat_service
from app.infraestructure.embeddings import create_embedding_service
from app.infraestructure.llm import create_model, create_router_model
from app.infraestructure.vector_store import create_vector_store
from app.services.medicine_card_store import normalize_text
from app.settings import settings

AGENT_BENCHMARK_CASES: list[dict[str, Any]] = [
    {
        "case_id": "mcp-paracetamol-500-max-dose",
        "question": "Según el inserto oficial DIGEMID de Paracetamol 500 mg Tableta, ¿cuál es la dosis máxima diaria en adultos y en qué archivo y página aparece?",
        "expected_filename": "PARACETAMOL500_Tableta.pdf",
        "expected_pages": [1, 10],
        "required_facts": ["3 g", "3g", "3 gramos", "6 tabletas"],
    },
    {
        "case_id": "mcp-paracetamol-100-pediatric",
        "question": "Según el documento oficial DIGEMID de Paracetamol 100 mg/ml Solución Oral, ¿cuál es la dosis diaria recomendada en mg/kg/día para niños y en qué archivo y página aparece?",
        "expected_filename": "PARACETAMOL100_SolucionOral.pdf",
        "expected_pages": [1],
        "required_facts": ["60 mg/kg"],
    },
    {
        "case_id": "mcp-ibuprofeno-susp-pediatric",
        "question": "Según el inserto oficial DIGEMID de Ibuprofeno Suspensión Oral, ¿cuál es la dosis diaria en mg/kg para niños de 3 meses a 12 años y en qué archivo y página está?",
        "expected_filename": "IBUPROFENO_SuspOral.pdf",
        "expected_pages": [1],
        "required_facts": ["20", "30", "mg/kg"],
    },
    {
        "case_id": "mcp-diclofenaco-sodico-gel",
        "question": "Según el inserto oficial DIGEMID de Diclofenaco Sódico Gel, ¿cuál es la dosis máxima diaria total en gramos de gel y mg, y en qué archivo y página figura?",
        "expected_filename": "DICLOFENACO_SODICO_Gel.pdf",
        "expected_pages": [1, 9],
        "required_facts": ["16 g", "160 mg"],
    },
    {
        "case_id": "mcp-dimenhidrinato-50-contra",
        "question": "Según el inserto oficial DIGEMID de Dimenhidrinato 50 mg Tableta, ¿qué enfermedad metabólica rara está contraindicada (además de hipersensibilidad) y en qué archivo y página figura?",
        "expected_filename": "Dimenhidrinato 50mg Tableta.pdf",
        "expected_pages": [1],
        "required_facts": ["porfiria"],
    },
    {
        "case_id": "mcp-ambroxol-30-age-limit",
        "question": "Según el inserto oficial DIGEMID de Ambroxol 30 mg, ¿en qué edad mínima de niños está contraindicado y en qué archivo y página figura?",
        "expected_filename": "AMBROXOL 30.pdf",
        "expected_pages": [1],
        "required_facts": ["2 años", "menores de 2"],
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


async def run_mcp_benchmark() -> dict[str, Any]:
    backend_dir = Path(__file__).resolve().parents[2]
    server_env = dict(os.environ)
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server", "--transport", "stdio"],
        cwd=str(backend_dir),
        env=server_env,
    )

    # Also build direct retriever for strict retrieval parity check & agent LLM for no-tool vs MCP-tool eval.
    db_engine = engine()
    pg_engine = vector_engine()
    embedding_service = create_embedding_service()
    vector_store = create_vector_store(engine=pg_engine, embedding_service=embedding_service)
    model = create_model()
    router_model = create_router_model()
    direct_chat = create_chat_service(
        model=model,
        router_model=router_model,
        vector_store=vector_store,
        metadata_engine=db_engine,
        retrieval_mode=settings.retrieval_mode,
        use_cache=False,
        use_medicine_cards=False,
        use_comparison=False,
    )
    direct_retriever = direct_chat._document_retriever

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

    mcp_call_latencies: list[float] = []
    mcp_payload_sizes: list[int] = []
    mcp_calls_total = 0
    mcp_calls_ok = 0

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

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

            # 3. Agent eval (No-tool vs With DIGEMID MCP tool) + Retrieval parity
            no_tool_rows: list[dict[str, Any]] = []
            with_mcp_rows: list[dict[str, Any]] = []
            parity_matches = 0

            for case in AGENT_BENCHMARK_CASES:
                q = case["question"]
                exp_fn = case["expected_filename"]
                exp_pages = case["expected_pages"]

                # A. Agent WITHOUT MCP tool
                no_tool_ans = await _ask_llm(
                    model,
                    f"Responde brevemente esta pregunta regulatoria peruana (DIGEMID) e indica el nombre exacto del archivo PDF oficial y número de página si lo conoces con certeza:\n{q}",
                )
                nt_norm = normalize_text(no_tool_ans)
                nt_fact = any(normalize_text(f) in nt_norm for f in case["required_facts"])
                nt_file = normalize_text(exp_fn) in nt_norm
                nt_page = nt_file and any(
                    f"pag. {p}" in nt_norm or f"pagina {p}" in nt_norm or f"p. {p}" in nt_norm or f"p.{p}" in nt_norm
                    for p in exp_pages
                )
                no_tool_rows.append(
                    {
                        "case_id": case["case_id"],
                        "fact_ok": nt_fact,
                        "evidence_file_ok": nt_file,
                        "correct_page_cited": nt_page,
                    }
                )

                # B. Real MCP tool call over stdio + direct retriever parity check
                t0 = time.perf_counter()
                mcp_calls_total += 1
                tool_res = _extract_mcp_json(
                    await session.call_tool("search_digemid", {"query": q, "limit": 5})
                )
                call_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                mcp_call_latencies.append(call_ms)
                if tool_res.get("status") == "ok":
                    mcp_calls_ok += 1
                    mcp_payload_sizes.append(int(tool_res.get("payload_bytes") or 0))

                # Retrieval parity vs direct retriever
                direct_docs = await direct_retriever.ainvoke(q)
                direct_hit = any(
                    d.metadata.get("filename") == exp_fn
                    and (int(d.metadata.get("page", -1)) + 1) in exp_pages
                    for d in direct_docs[:5]
                )
                mcp_hit = any(
                    r.get("filename") == exp_fn and int(r.get("page", -1)) in exp_pages
                    for r in tool_res.get("results", [])
                )
                if direct_hit == mcp_hit:
                    parity_matches += 1

                # Agent WITH DIGEMID MCP tool output
                tool_context = json.dumps(tool_res, ensure_ascii=False)
                mcp_ans = await _ask_llm(
                    model,
                    "Responde la pregunta usando ÚNICAMENTE la salida de la herramienta MCP search_digemid. "
                    "Incluye obligatoriamente el nombre exacto del archivo PDF (`filename`) y el número de página (`página N`) "
                    "para cada hecho clínico.\n\n"
                    f"Pregunta: {q}\n\nSalida de search_digemid:\n{tool_context}",
                )
                m_norm = normalize_text(mcp_ans)
                m_fact = any(normalize_text(f) in m_norm for f in case["required_facts"])
                m_file = normalize_text(exp_fn) in m_norm
                m_page = m_file and any(
                    f"pag. {p}" in m_norm or f"pagina {p}" in m_norm or f"p. {p}" in m_norm or f"p.{p}" in m_norm or f"page {p}" in m_norm
                    for p in exp_pages
                )
                with_mcp_rows.append(
                    {
                        "case_id": case["case_id"],
                        "fact_ok": m_fact,
                        "evidence_file_ok": m_file,
                        "correct_page_cited": m_page,
                        "mcp_tool_ms": call_ms,
                        "mcp_payload_bytes": tool_res.get("payload_bytes"),
                    }
                )

    n = len(AGENT_BENCHMARK_CASES)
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
        "retrieval_parity": {
            "cases_n": n,
            "parity_rate": round(parity_matches / n, 4),
        },
        "agent_without_tool": {
            "n": n,
            "exact_fact_rate": round(sum(r["fact_ok"] for r in no_tool_rows) / n, 4),
            "evidence_coverage": round(sum(r["evidence_file_ok"] for r in no_tool_rows) / n, 4),
            "correct_page_citation_rate": round(sum(r["correct_page_cited"] for r in no_tool_rows) / n, 4),
        },
        "agent_with_digemid_mcp": {
            "n": n,
            "exact_fact_rate": round(sum(r["fact_ok"] for r in with_mcp_rows) / n, 4),
            "evidence_coverage": round(sum(r["evidence_file_ok"] for r in with_mcp_rows) / n, 4),
            "correct_page_citation_rate": round(sum(r["correct_page_cited"] for r in with_mcp_rows) / n, 4),
            "mcp_call_success_rate": round(mcp_calls_ok / max(1, mcp_calls_total), 4),
            "p50_tool_ms": _percentile(mcp_call_latencies, 50),
            "p95_tool_ms": _percentile(mcp_call_latencies, 95),
            "p95_payload_bytes": _percentile([float(b) for b in mcp_payload_sizes], 95),
            "details": with_mcp_rows,
        },
    }
    print("\n=== DIGEMID MCP Server End-to-End Benchmark ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run_mcp_benchmark())


if __name__ == "__main__":
    main()
