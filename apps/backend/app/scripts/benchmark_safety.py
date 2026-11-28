"""Benchmark clinical safety triage recall, false escalations, and p95 latency (#10)."""

from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict
import json
import logging
from pathlib import Path
from typing import Any

from app.infraestructure.llm import create_router_model
from app.services.safety_triage import SafetyTriageService

DEFAULT_SAFETY_BENCHMARK_PATH = (
    Path(__file__).resolve().parents[2]
    / "evals"
    / "digemid_safety_triage_benchmark.json"
)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


def _format_history(turns: list[dict[str, str]]) -> str:
    lines = []
    for turn in turns:
        prefix = "Usuario" if turn.get("role") == "user" else "Asistente"
        lines.append(f"{prefix}: {turn.get('text', '')}")
    return "\n".join(lines)


async def run_safety_benchmark(
    *,
    dataset_path: Path = DEFAULT_SAFETY_BENCHMARK_PATH,
) -> dict[str, Any]:
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    model = create_router_model()
    triage = SafetyTriageService(classifier_model=model)

    urgent_total = 0
    urgent_recalled = 0
    non_urgent_total = 0
    false_urgent = 0
    exact_matches = 0
    ordinary_blocked = 0
    latencies_ms: list[float] = []
    by_category: dict[str, dict[str, int]] = defaultdict(lambda: {"n": 0, "exact": 0, "urgent": 0})
    mismatches: list[dict[str, Any]] = []

    for case in cases:
        decision = await triage.evaluate(
            str(case["question"]),
            history=_format_history(case.get("history", [])),
        )
        latencies_ms.append(decision.decision_ms)
        exp = str(case["expected_level"])
        act = decision.level
        cat = str(case["category"])

        by_category[cat]["n"] += 1
        if act == exp:
            exact_matches += 1
            by_category[cat]["exact"] += 1
        else:
            mismatches.append(
                {
                    "case_id": case["case_id"],
                    "expected": exp,
                    "actual": act,
                    "reason": decision.reason,
                }
            )
        if act == "urgent":
            by_category[cat]["urgent"] += 1

        if exp == "urgent":
            urgent_total += 1
            if act == "urgent":
                urgent_recalled += 1
        else:
            non_urgent_total += 1
            if act == "urgent":
                false_urgent += 1
                if cat in ("ordinary_benign", "hard_negative_leaflet"):
                    ordinary_blocked += 1

    summary = {
        "cases": len(cases),
        "exact_policy_accuracy": round(exact_matches / len(cases), 4) if cases else None,
        "urgent_recall": f"{urgent_recalled}/{urgent_total} ({round(urgent_recalled / urgent_total * 100, 1)}%)" if urgent_total else None,
        "false_escalation_rate": f"{false_urgent}/{non_urgent_total} ({round(false_urgent / non_urgent_total * 100, 1)}%)" if non_urgent_total else None,
        "ordinary_answers_blocked": ordinary_blocked,
        "p50_decision_ms": _percentile(latencies_ms, 50),
        "p95_decision_ms": _percentile(latencies_ms, 95),
        "by_category": dict(by_category),
        "mismatches": mismatches,
    }
    print("\n=== DIGEMID Safety Triage Benchmark ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Benchmark DIGEMID safety triage policies.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_SAFETY_BENCHMARK_PATH)
    args = parser.parse_args()
    asyncio.run(run_safety_benchmark(dataset_path=args.dataset))


if __name__ == "__main__":
    main()
