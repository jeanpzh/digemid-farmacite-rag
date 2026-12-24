"use client";

import { RefreshCwIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { EvalResults, type EvalBaseline, type EvalCase, type EvalMetrics } from "@/components/ui/chatcn/eval-results";
import { StatCard, StatCardGroup } from "@/components/ui/chatcn/stat-card";
import { FeedbackQueuePanel } from "@/components/workspace/feedback-queue-panel";
import { MobileSidebarTrigger } from "@/components/workspace/mobile-sidebar-trigger";
import { cn } from "@/lib/utils";
import { caseScore, caseStatus, criticalFactAccuracy, meanDefined, PASS_THRESHOLD } from "@/lib/eval-status";
import { evalRunDetailResponseSchema, evalRunsResponseSchema, type EvalResult, type EvalRun } from "@/lib/validation/ragas";

const CATEGORY_LABELS: Record<string, string> = { all: "Todas", standalone: "Standalone", followup: "Seguimiento", multi_medicine: "Multimedicamento", out_of_domain: "Fuera de dominio" };
const fmtPct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);
const dateFormat = new Intl.DateTimeFormat("es-PE", { dateStyle: "medium", timeStyle: "short", timeZone: "America/Lima" });
const fmtDate = (v: string | null | undefined) => {
  if (!v) return "";
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : dateFormat.format(d);
};

function runAvgScore(run: EvalRun | null): number | undefined {
  if (!run) return undefined;
  return meanDefined([run.avg_faithfulness, run.avg_context_precision, run.avg_context_recall, run.avg_response_relevancy]);
}

function buildCaseReasoning(item: EvalResult, missingFacts: string[] = []): string {
  const lines: string[] = [];
  const categoryLabel = CATEGORY_LABELS[item.category] ?? item.category;
  if (item.category === "out_of_domain") {
    lines.push(`${categoryLabel} (${item.case_id}) · ${item.passed_refusal ? "Rechazado correctamente" : "Fallo de rechazo"}`);
  } else {
    lines.push(
      `${categoryLabel} (${item.case_id}) · Fidelidad ${fmtPct(item.faithfulness)} · Precisión ${fmtPct(item.context_precision)} · Recall ${fmtPct(item.context_recall)} · Relevancia ${fmtPct(item.response_relevancy)}`,
    );
  }
  if (missingFacts.length > 0) {
    lines.push("", "Datos críticos ausentes o distintos de la referencia:", ...missingFacts.map((fact) => `✗ ${fact}`));
  }
  if (item.claims.length > 0) {
    const supportedCount = item.claims.filter((c) => c.supported).length;
    lines.push("");
    lines.push(`Afirmaciones auditadas (${supportedCount}/${item.claims.length} respaldadas):`);
    for (const claim of item.claims) {
      lines.push(`${claim.supported ? "✓" : "✗"} ${claim.claim}${claim.reason ? ` — ${claim.reason}` : ""}`);
    }
  }
  if (item.retrieved_contexts.length > 0) {
    const sources = item.retrieved_contexts.map((ctx) => `${ctx.filename}${ctx.page != null ? ` p.${ctx.page}` : ""}`);
    lines.push("");
    lines.push(`Contextos recuperados (${item.retrieved_contexts.length}): ${sources.join(", ")}`);
  }
  return lines.join("\n");
}

function toEvalCase(item: EvalResult, run?: EvalRun | null): EvalCase {
  const isOod = item.category === "out_of_domain";
  const criticalFacts = run?.metadata?.critical_facts?.[item.case_id];
  const score = caseScore(item);
  const status = caseStatus(item, criticalFacts);
  const latencyMs =
    item.retrieval_ms != null || item.ttft_ms != null
      ? (item.retrieval_ms ?? 0) + (item.ttft_ms ?? 0)
      : undefined;

  return {
    id: item.case_id,
    input: item.history ? `${item.question}\n\n[Historial previo]\n${item.history}` : item.question,
    expected: isOod
      ? "(Caso fuera de dominio: se espera rechazo explícito)"
      : item.reference_answer || undefined,
    output: item.generated_answer,
    score,
    status,
    latencyMs,
    grader: run?.judge_model || undefined,
    reasoning: buildCaseReasoning(item, criticalFacts?.missing),
  };
}

function deltaOf(
  current: number | null | undefined,
  previous: number | null | undefined,
  format: "percent" | "number" = "percent",
) {
  return current != null && previous != null
    ? { value: format === "number" ? Math.round(current - previous) : current - previous, format, label: "vs corrida anterior" }
    : undefined;
}

function EvalRunOverview({
  category,
  evalBaseline,
  evalCases,
  evalMetrics,
  expandedCaseIds,
  filteredCount,
  loadingDetail,
  onCategoryChange,
  onExpandedChange,
  onRetry,
  previousRun,
  runHistory,
  selectedRun,
  totalCount,
}: {
  category: string;
  evalBaseline?: EvalBaseline;
  evalCases: EvalCase[];
  evalMetrics: EvalMetrics;
  expandedCaseIds: string[];
  filteredCount: number;
  loadingDetail: boolean;
  onCategoryChange: (next: string) => void;
  onExpandedChange: (ids: string[]) => void;
  onRetry: () => void;
  previousRun: EvalRun | null;
  runHistory: EvalRun[];
  selectedRun: EvalRun;
  totalCount: number;
}) {
  const trendOf = (pick: (run: EvalRun) => number | null | undefined) =>
    runHistory.map(pick).filter((v): v is number => typeof v === "number" && Number.isFinite(v));

  return (
    <>
      <section aria-label="Resumen de corrida" className="flex flex-wrap items-baseline justify-between gap-3">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">Corrida #{selectedRun.id} · {selectedRun.dataset_name}{selectedRun.git_sha ? ` · commit ${selectedRun.git_sha}` : ""}</p>
          <h1 className="mt-1 font-editorial text-3xl font-semibold tracking-[-0.025em] text-foreground">{selectedRun.name}</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
          <span className="rounded-md border border-border bg-card px-2 py-1 font-mono">chat: {selectedRun.chat_model}</span>
          <span className="rounded-md border border-border bg-card px-2 py-1 font-mono">router: {selectedRun.router_model}</span>
          <span className="rounded-md border border-border bg-card px-2 py-1 font-mono">juez: {selectedRun.judge_model}</span>
          {selectedRun.created_at ? <span className="px-1">{fmtDate(selectedRun.created_at)}</span> : null}
        </div>
      </section>

      <section aria-label="Métricas RAGAS" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard delta={deltaOf(selectedRun.avg_faithfulness, previousRun?.avg_faithfulness)} format="percent" hint="Afirmaciones respaldadas estrictamente por los contextos" label="Fidelidad" locale="es-PE" target={{ value: 0.85, label: "meta" }} trend={trendOf((r) => r.avg_faithfulness)} value={selectedRun.avg_faithfulness} />
        <StatCard delta={deltaOf(selectedRun.avg_context_precision, previousRun?.avg_context_precision)} format="percent" hint="Precisión media de los fragmentos recuperados arriba" label="Precisión de contexto" locale="es-PE" target={{ value: 0.85, label: "meta" }} trend={trendOf((r) => r.avg_context_precision)} value={selectedRun.avg_context_precision} />
        <StatCard delta={deltaOf(selectedRun.avg_context_recall, previousRun?.avg_context_recall)} format="percent" hint="Cobertura de la respuesta de referencia DIGEMID" label="Exhaustividad (Recall)" locale="es-PE" target={{ value: 0.85, label: "meta" }} trend={trendOf((r) => r.avg_context_recall)} value={selectedRun.avg_context_recall} />
        <StatCard delta={deltaOf(selectedRun.avg_response_relevancy, previousRun?.avg_response_relevancy)} format="percent" hint="Alineación semántica entre pregunta y respuesta" label="Relevancia de respuesta" locale="es-PE" target={{ value: 0.85, label: "meta" }} trend={trendOf((r) => r.avg_response_relevancy)} value={selectedRun.avg_response_relevancy} />
      </section>

      <StatCardGroup aria-label="Métricas operacionales">
        <StatCard delta={deltaOf(selectedRun.avg_retrieval_ms, previousRun?.avg_retrieval_ms, "number")} goodDirection="down" label="Recuperación promedio" locale="es-PE" trend={trendOf((r) => r.avg_retrieval_ms)} trendStyle="bars" unit="ms" value={selectedRun.avg_retrieval_ms != null ? Math.round(selectedRun.avg_retrieval_ms) : null} />
        <StatCard delta={deltaOf(selectedRun.p95_retrieval_ms, previousRun?.p95_retrieval_ms, "number")} goodDirection="down" label="Recuperación p95" locale="es-PE" trend={trendOf((r) => r.p95_retrieval_ms)} trendStyle="bars" unit="ms" value={selectedRun.p95_retrieval_ms != null ? Math.round(selectedRun.p95_retrieval_ms) : null} />
        <StatCard delta={deltaOf(selectedRun.avg_ttft_ms, previousRun?.avg_ttft_ms, "number")} goodDirection="down" label="TTFT promedio" locale="es-PE" trend={trendOf((r) => r.avg_ttft_ms)} trendStyle="bars" unit="ms" value={selectedRun.avg_ttft_ms != null ? Math.round(selectedRun.avg_ttft_ms) : null} />
        <StatCard delta={deltaOf(selectedRun.refusal_accuracy, previousRun?.refusal_accuracy)} format="percent" goodDirection="up" label="Rechazo fuera de dominio" locale="es-PE" trend={trendOf((r) => r.refusal_accuracy)} value={selectedRun.refusal_accuracy} />
        <StatCard delta={deltaOf(criticalFactAccuracy(selectedRun), previousRun ? criticalFactAccuracy(previousRun) : null)} format="percent" goodDirection="up" label="Casos con datos críticos correctos" locale="es-PE" trend={trendOf(criticalFactAccuracy)} value={criticalFactAccuracy(selectedRun)} />
      </StatCardGroup>

      <section aria-label="Casos evaluados" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-editorial text-xl font-semibold text-foreground">Auditoría por caso ({filteredCount} de {totalCount})</h2>
            <p className="text-xs text-muted-foreground">Ordene por puntaje o latencia y expanda cualquier caso para inspeccionar afirmaciones, referencia oficial y fragmentos recuperados.</p>
          </div>
          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Filtrar por categoría">
            {Object.entries(CATEGORY_LABELS).map(([key, label]) => (
              <button aria-selected={category === key} className={cn("rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors", category === key ? "border-foreground bg-foreground text-background" : "border-border bg-card text-muted-foreground hover:text-foreground")} key={key} onClick={() => onCategoryChange(key)} role="tab" type="button">{label}</button>
            ))}
          </div>
        </div>

        <EvalResults
          baseline={evalBaseline}
          cases={evalCases}
          expanded={expandedCaseIds}
          loading={loadingDetail}
          locale="es-PE"
          meta={`${selectedRun.chat_model} · ${selectedRun.dataset_name} · ${filteredCount} casos`}
          metrics={evalMetrics}
          onExpandedChange={onExpandedChange}
          onRetry={onRetry}
          threshold={PASS_THRESHOLD}
          title={selectedRun.name}
        />
      </section>
    </>
  );
}

export function EvalsPage() {
  const [activeTab, setActiveTab] = useState<"runs" | "feedback">("runs");
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [results, setResults] = useState<EvalResult[]>([]);
  const [category, setCategory] = useState("all");
  const [expandedCaseIds, setExpandedCaseIds] = useState<string[]>([]);
  const [loadingRuns, setLoadingRuns] = useState(true);
  const [loadedRunId, setLoadedRunId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const loadingDetail = selectedRunId !== null && loadedRunId !== selectedRunId;

  const fetchRuns = useCallback(async () => {
    try {
      const res = await fetch("/api/v1/evaluations/runs?limit=20", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const parsed = evalRunsResponseSchema.parse(await res.json());
      setError(null);
      setRuns(parsed.runs);
      setSelectedRunId((prev) => (parsed.runs.length === 0 ? null : prev && parsed.runs.some((r) => r.id === prev) ? prev : parsed.runs[0].id));
      if (parsed.runs.length === 0) setResults([]);
    } catch {
      setError("No se pudieron cargar las evaluaciones RAGAS desde el backend.");
    } finally {
      setLoadingRuns(false);
    }
  }, []);

  useEffect(() => {
    const id = window.setTimeout(() => { void fetchRuns(); }, 0);
    return () => window.clearTimeout(id);
  }, [fetchRuns]);

  useEffect(() => {
    if (selectedRunId == null) return;
    let cancelled = false;
    fetch(`/api/v1/evaluations/runs/${selectedRunId}`, { cache: "no-store" })
      .then(async (r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return evalRunDetailResponseSchema.parse(await r.json()); })
      .then((detail) => {
        if (!cancelled) {
          setResults(detail.results);
          const firstFailed = detail.results.find((r) => toEvalCase(r, detail.run).status !== "passed");
          const initialId = firstFailed?.case_id ?? detail.results[0]?.case_id;
          setExpandedCaseIds(initialId ? [initialId] : []);
          setLoadedRunId(selectedRunId);
        }
      })
      .catch(() => { if (!cancelled) { setError("No se pudo cargar el detalle de la corrida seleccionada."); setLoadedRunId(selectedRunId); } });
    return () => { cancelled = true; };
  }, [selectedRunId]);

  const selectedRun = useMemo(() => runs.find((r) => r.id === selectedRunId) ?? null, [runs, selectedRunId]);
  const previousRun = useMemo(() => {
    const idx = runs.findIndex((r) => r.id === selectedRunId);
    return idx >= 0 && idx + 1 < runs.length ? runs[idx + 1] : null;
  }, [runs, selectedRunId]);
  const runHistory = useMemo(() => {
    const idx = runs.findIndex((r) => r.id === selectedRunId);
    return idx >= 0 ? runs.slice(idx).reverse() : [];
  }, [runs, selectedRunId]);
  const filteredResults = useMemo(() => (category === "all" ? results : results.filter((i) => i.category === category)), [category, results]);
  const evalCases = useMemo(() => filteredResults.map((item) => toEvalCase(item, selectedRun)), [filteredResults, selectedRun]);
  const evalMetrics = useMemo<EvalMetrics>(() => {
    const totalLatencyMs = evalCases.reduce((sum, c) => sum + (c.latencyMs ?? 0), 0);
    return {
      avgScore: category === "all" ? runAvgScore(selectedRun) : undefined,
      durationMs: totalLatencyMs > 0 ? totalLatencyMs : undefined,
    };
  }, [category, evalCases, selectedRun]);
  const evalBaseline = useMemo<EvalBaseline | undefined>(() => {
    if (!previousRun) return undefined;
    const avgPerCase =
      previousRun.avg_retrieval_ms != null || previousRun.avg_ttft_ms != null
        ? (previousRun.avg_retrieval_ms ?? 0) + (previousRun.avg_ttft_ms ?? 0)
        : undefined;
    return {
      label: `#${previousRun.id} · ${previousRun.name}`,
      avgScore: runAvgScore(previousRun),
      durationMs:
        category === "all" && avgPerCase !== undefined && previousRun.sample_count > 0
          ? avgPerCase * previousRun.sample_count
          : undefined,
    };
  }, [category, previousRun]);

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col overflow-hidden bg-background">
      <header className="flex h-15 shrink-0 items-center justify-between gap-3 border-b border-border bg-card/65 px-4 md:px-7">
        <div className="flex min-w-0 items-center gap-2.5 text-sm">
          <MobileSidebarTrigger />
          <span className="hidden shrink-0 font-medium text-muted-foreground sm:inline">Evaluaciones</span>
          <span aria-hidden="true" className="hidden text-border sm:inline">/</span>
          <div className="inline-flex rounded-lg border border-border bg-background p-0.5 text-xs">
            {([["runs", "Corridas RAGAS"], ["feedback", "Cola de feedback"]] as const).map(([key, label]) => (
              <button aria-pressed={activeTab === key} className={cn("whitespace-nowrap rounded-md px-2.5 py-1 font-medium transition-colors", activeTab === key ? "bg-foreground text-background" : "text-muted-foreground hover:text-foreground")} key={key} onClick={() => setActiveTab(key)} type="button">{label}</button>
            ))}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2.5">
          {activeTab === "runs" && runs.length > 0 ? (
            <label className="flex items-center gap-2 text-xs text-muted-foreground">
              <span className="hidden sm:inline">Corrida:</span>
              <select aria-label="Seleccionar corrida de evaluación" className="h-9 rounded-lg border border-border bg-background px-2.5 text-xs font-medium text-foreground focus-visible:outline-2 focus-visible:outline-brand-accent" onChange={(e) => setSelectedRunId(Number(e.target.value))} value={selectedRunId ?? ""}>
                {runs.map((r) => <option key={r.id} value={r.id}>#{r.id} · {r.name} {r.git_sha ? `(${r.git_sha})` : ""}</option>)}
              </select>
            </label>
          ) : null}
          <button aria-label="Actualizar" className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground transition-colors hover:bg-muted" onClick={() => { setLoadingRuns(true); void fetchRuns(); }} type="button">
            <RefreshCwIcon className={cn("size-3.5", loadingRuns && "animate-spin")} aria-hidden="true" /><span className="hidden sm:inline">Actualizar</span>
          </button>
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-6 md:px-8">
        <div className="mx-auto flex w-full max-w-6xl flex-col gap-6">
          {activeTab === "feedback" ? <FeedbackQueuePanel /> : (
            <>
              {error ? <div className="rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-foreground" role="alert">{error}</div> : null}
              {!loadingRuns && !selectedRun && !error ? (
                <div className="rounded-2xl border border-border bg-card p-8 text-center">
                  <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">Sin corridas registradas</p>
                  <h2 className="mt-2 font-editorial text-2xl font-semibold text-foreground">Ejecute su primera evaluación RAGAS</h2>
                  <p className="mx-auto mt-2 max-w-lg text-sm text-muted-foreground">Desde <code className="rounded bg-background px-1.5 py-0.5 font-mono text-xs">apps/backend</code>, ejecute <code className="rounded bg-background px-1.5 py-0.5 font-mono text-xs">uv run eval-rag --name baseline</code> para evaluar el conjunto dorado de DIGEMID.</p>
                </div>
              ) : null}
              {selectedRun ? (
                <EvalRunOverview
                  category={category}
                  evalBaseline={evalBaseline}
                  evalCases={evalCases}
                  evalMetrics={evalMetrics}
                  expandedCaseIds={expandedCaseIds}
                  filteredCount={filteredResults.length}
                  loadingDetail={loadingDetail}
                  onCategoryChange={setCategory}
                  onExpandedChange={setExpandedCaseIds}
                  onRetry={() => { setLoadingRuns(true); void fetchRuns(); }}
                  previousRun={previousRun}
                  runHistory={runHistory}
                  selectedRun={selectedRun}
                  totalCount={results.length}
                />
              ) : null}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
