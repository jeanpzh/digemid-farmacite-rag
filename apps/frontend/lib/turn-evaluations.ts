import {
  citationVerificationReportSchema,
  type CitationVerificationReport,
} from "@/lib/validation/citation-verification";
import type { Citation } from "@/lib/validation/rag-stream";
import { turnEvaluationSchema, type TurnEvaluation } from "@/lib/validation/ragas";

export async function verifyTurnCitations(
  payload: { question: string; answer: string; citations: Citation[] },
  signal?: AbortSignal,
): Promise<CitationVerificationReport> {
  const response = await fetch("/api/v1/evaluations/verify-citations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question: payload.question,
      answer: payload.answer,
      citations: payload.citations.map((c) => ({
        label: c.label,
        chunk_id: c.source.chunkId,
        filename: c.source.filename,
        page: c.location.page,
        excerpt: c.excerpt,
      })),
    }),
    signal,
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return citationVerificationReportSchema.parse(await response.json());
}

export async function evaluateTurnRagas(
  payload: { question: string; answer: string; citations: Citation[] },
  signal?: AbortSignal,
): Promise<TurnEvaluation> {
  const response = await fetch("/api/v1/evaluations/turn", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question: payload.question,
      answer: payload.answer,
      contexts: payload.citations.map((c) => c.excerpt),
    }),
    signal,
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return turnEvaluationSchema.parse(await response.json());
}
