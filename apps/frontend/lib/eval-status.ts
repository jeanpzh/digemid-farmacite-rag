import type { EvalResult, EvalRun } from "@/lib/validation/ragas";

export const PASS_THRESHOLD = 0.85;

type CriticalFacts = NonNullable<NonNullable<EvalRun["metadata"]>["critical_facts"]>[string];
type ScoredResult = Pick<
  EvalResult,
  "category" | "context_precision" | "context_recall" | "faithfulness" | "passed_refusal" | "response_relevancy"
>;

export function meanDefined(values: Array<number | null | undefined>): number | undefined {
  const nums = values.filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  return nums.length > 0 ? nums.reduce((sum, v) => sum + v, 0) / nums.length : undefined;
}

export function caseScore(item: ScoredResult): number | undefined {
  if (item.category === "out_of_domain") return item.passed_refusal ? 1 : 0;
  return meanDefined([item.faithfulness, item.context_precision, item.context_recall, item.response_relevancy]);
}

/** A wrong dose, interval or age fails the case no matter how high the RAGAS average is. */
export function caseStatus(item: ScoredResult, criticalFacts?: CriticalFacts): "passed" | "failed" {
  if (criticalFacts?.passed === false) return "failed";
  const score = caseScore(item);
  return score !== undefined && score >= PASS_THRESHOLD ? "passed" : "failed";
}

/** Null for runs recorded before critical facts existed. */
export function criticalFactAccuracy(run: Pick<EvalRun, "metadata">): number | null {
  const checks = Object.values(run.metadata?.critical_facts ?? {});
  return checks.length > 0 ? checks.filter((check) => check.passed).length / checks.length : null;
}
