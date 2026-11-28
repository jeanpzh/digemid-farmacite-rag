"""Benchmark claim-level citation verification: deterministic-only vs LLM judge (#1)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from app.infraestructure.llm import create_judge_model
from app.services.citation_verifier import CitationPassage, CitationVerifier
from app.settings import settings

DEFAULT_CITATION_BENCHMARK_PATH = (
    Path(__file__).resolve().parents[2]
    / "evals"
    / "digemid_citation_verification_benchmark.json"
)

_UNSUPPORTED_VERDICTS = {
    "contradicted",
    "insufficient_evidence",
    "missing_citation",
    "unknown_citation",
}


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


async def run_citation_benchmark(
    *,
    dataset_path: Path = DEFAULT_CITATION_BENCHMARK_PATH,
    deterministic_only: bool = False,
) -> dict[str, Any]:
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    judge_model = None if deterministic_only else create_judge_model()
    verifier = CitationVerifier(
        judge_model=judge_model,
        judge_model_name=settings.eval_judge_model,
    )

    total_claims = 0
    exact_matches = 0
    tp_unsupported = 0
    fp_unsupported = 0
    fn_unsupported = 0
    wrong_page_total = 0
    wrong_page_caught = 0
    unknown_labels = 0
    unchecked = 0
    latencies_ms: list[float] = []

    for case in cases:
        passages = [CitationPassage.model_validate(item) for item in case["citations"]]
        report = await verifier.verify(
            question=case["question"],
            answer=case["answer"],
            citations=passages,
            deterministic_only=deterministic_only,
        )
        latencies_ms.append(report.latency_ms)

        expected = list(case["expected_verdicts"])
        actual = [c.verdict for c in report.claims]
        for idx, exp in enumerate(expected):
            total_claims += 1
            act = actual[idx] if idx < len(actual) else "unchecked"
            if act == exp:
                exact_matches += 1
            if act == "unknown_citation":
                unknown_labels += 1
            if act == "unchecked":
                unchecked += 1

            exp_bad = exp in _UNSUPPORTED_VERDICTS
            act_bad = act in _UNSUPPORTED_VERDICTS
            if exp_bad and act_bad:
                tp_unsupported += 1
            elif not exp_bad and act_bad:
                fp_unsupported += 1
            elif exp_bad and not act_bad:
                fn_unsupported += 1

            if case["category"] == "wrong_page":
                wrong_page_total += 1
                if act_bad:
                    wrong_page_caught += 1

    unsupported_recall = (
        round(tp_unsupported / (tp_unsupported + fn_unsupported), 4)
        if (tp_unsupported + fn_unsupported) > 0
        else None
    )
    unsupported_precision = (
        round(tp_unsupported / (tp_unsupported + fp_unsupported), 4)
        if (tp_unsupported + fp_unsupported) > 0
        else None
    )
    summary = {
        "mode": "deterministic_only" if deterministic_only else f"judge:{settings.eval_judge_model}",
        "cases": len(cases),
        "claims": total_claims,
        "exact_verdict_accuracy": round(exact_matches / total_claims, 4) if total_claims else None,
        "unsupported_claim_recall": unsupported_recall,
        "unsupported_claim_precision": unsupported_precision,
        "wrong_page_catch_rate": (
            round(wrong_page_caught / wrong_page_total, 4) if wrong_page_total else None
        ),
        "unknown_label_rate": round(unknown_labels / total_claims, 4) if total_claims else None,
        "unchecked_rate": round(unchecked / total_claims, 4) if total_claims else None,
        "p50_ms": _percentile(latencies_ms, 50),
        "p95_ms": _percentile(latencies_ms, 95),
    }
    return summary


async def _run_both(dataset_path: Path) -> None:
    det = await run_citation_benchmark(dataset_path=dataset_path, deterministic_only=True)
    full = await run_citation_benchmark(dataset_path=dataset_path, deterministic_only=False)
    print("\n=== DIGEMID Citation Verification Benchmark ===")
    for row in (det, full):
        print(json.dumps(row, ensure_ascii=False))


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Benchmark claim-level citation verification.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_CITATION_BENCHMARK_PATH)
    args = parser.parse_args()
    asyncio.run(_run_both(args.dataset))


if __name__ == "__main__":
    main()
