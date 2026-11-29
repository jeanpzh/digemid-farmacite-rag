import type { TurnMetrics } from "@/lib/validation/rag-stream";

const STAGE_ORDER = [
  "language_rewrite",
  "safety_triage",
  "medicine_card",
  "comparison",
  "cache_lookup",
  "router",
  "embedding",
  "pgvector",
  "lexical",
  "fusion",
  "enrich",
  "rerank",
  "retrieval",
  "generation",
] as const;

const STAGE_LABELS: Record<string, string> = {
  language_rewrite: "Reescritura Quechua → ES",
  safety_triage: "Triaje de seguridad",
  medicine_card: "Ficha estructurada",
  comparison: "Comparación verificada",
  cache_lookup: "Búsqueda en caché",
  router: "Enrutador LLM",
  embedding: "Embeddings",
  pgvector: "Búsqueda vectorial",
  lexical: "Búsqueda léxica",
  fusion: "Fusión RRF",
  enrich: "Metadatos",
  rerank: "Reranking",
  retrieval: "Recuperación total",
  generation: "Generación",
};

export type StageMetricRow = {
  key: string;
  label: string;
  ms: number;
};

export type TurnMetricsSummary = {
  firstTokenMs: number | null;
  totalMs: number | null;
  totalTokens: number | null;
  stageRows: StageMetricRow[];
};

export function formatDurationMs(ms: number | null | undefined): string {
  if (ms == null || Number.isNaN(ms)) return "—";
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)} s`;
  return `${Math.round(ms)} ms`;
}

export function formatCostUsd(usd: number | null | undefined): string {
  if (usd == null || Number.isNaN(usd)) return "—";
  if (usd === 0) return "$0.00";
  if (usd < 0.00001) return "<$0.00001";
  if (usd < 0.01) return `$${usd.toFixed(5)}`;
  return `$${usd.toFixed(4)}`;
}

export function summarizeTurnMetrics(metrics: TurnMetrics): TurnMetricsSummary {
  const durations = metrics.durations_ms ?? {};
  const marks = metrics.marks_ms ?? {};

  const firstTokenMs =
    typeof marks.first_token === "number" ? marks.first_token : null;

  let totalMs: number | null = null;
  if (
    typeof durations.retrieval === "number" ||
    typeof durations.generation === "number"
  ) {
    totalMs = (durations.retrieval ?? 0) + (durations.generation ?? 0);
  } else if (firstTokenMs != null) {
    totalMs = firstTokenMs;
  }

  let totalTokens: number | null = null;
  if (metrics.usage.length > 0) {
    let sum = 0;
    let complete = true;
    for (const item of metrics.usage) {
      if (item.input_tokens == null || item.output_tokens == null) {
        complete = false;
        break;
      }
      sum += item.input_tokens + item.output_tokens;
    }
    totalTokens = complete ? sum : null;
  }

  const knownKeys = new Set<string>(STAGE_ORDER);
  const stageRows: StageMetricRow[] = [];
  for (const key of STAGE_ORDER) {
    if (typeof durations[key] === "number") {
      stageRows.push({
        key,
        label: STAGE_LABELS[key] ?? key,
        ms: durations[key],
      });
    }
  }
  for (const [key, ms] of Object.entries(durations)) {
    if (!knownKeys.has(key) && typeof ms === "number") {
      stageRows.push({ key, label: STAGE_LABELS[key] ?? key, ms });
    }
  }

  return {
    firstTokenMs,
    totalMs,
    totalTokens,
    stageRows,
  };
}
