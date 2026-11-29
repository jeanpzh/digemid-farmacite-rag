"use client";

import {
  CheckCircle2Icon,
  DownloadIcon,
  PlayIcon,
  RefreshCwIcon,
  SaveIcon,
  ShieldAlertIcon,
  XCircleIcon,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  FEEDBACK_REASON_LABELS,
  feedbackListResponseSchema,
  feedbackReplayResponseSchema,
  type FeedbackDraft,
  type FeedbackMetrics,
  type FeedbackReplayEval,
} from "@/lib/validation/feedback";

const STATUS_LABELS = {
  all: "Todos",
  draft: "Borradores",
  approved: "Aprobados",
  rejected: "Rechazados",
} as const;

function parseSourcesInput(raw: string): Array<{ filename: string; page: number | null }> {
  return raw
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const idx = line.lastIndexOf(":");
      if (idx > 0) {
        const maybePage = Number(line.slice(idx + 1).trim());
        if (Number.isInteger(maybePage) && maybePage >= 1) {
          return { filename: line.slice(0, idx).trim(), page: maybePage };
        }
      }
      return { filename: line, page: null };
    });
}

function formatSourcesInput(sources: FeedbackDraft["expected_sources"]): string {
  return sources
    .map((s) => (s.page != null ? `${s.filename}:${s.page}` : s.filename))
    .join("\n");
}

function pct(value: number | null | undefined): string {
  if (value == null) return "—";
  return `${Math.round(value * 100)}%`;
}

export function FeedbackQueuePanel() {
  const [drafts, setDrafts] = useState<FeedbackDraft[]>([]);
  const [metrics, setMetrics] = useState<FeedbackMetrics | null>(null);
  const [statusFilter, setStatusFilter] = useState<"all" | "draft" | "approved" | "rejected">("all");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const fetchQueue = useCallback(async (showSpinner = true) => {
    if (showSpinner) setLoading(true);
    try {
      const response = await fetch("/api/v1/evaluations/feedback?status=all&limit=100", {
        cache: "no-store",
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const parsed = feedbackListResponseSchema.parse(await response.json());
      setDrafts(parsed.drafts);
      setMetrics(parsed.metrics);
      setError(null);
      setSelectedId((prev) =>
        prev && parsed.drafts.some((d) => d.id === prev)
          ? prev
          : parsed.drafts[0]?.id ?? null,
      );
    } catch {
      setError("No se pudo cargar la cola de feedback.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetch("/api/v1/evaluations/feedback?status=all&limit=100", { cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return feedbackListResponseSchema.parse(await response.json());
      })
      .then((parsed) => {
        if (!active) return;
        setDrafts(parsed.drafts);
        setMetrics(parsed.metrics);
        setError(null);
        setSelectedId((prev) =>
          prev && parsed.drafts.some((d) => d.id === prev)
            ? prev
            : parsed.drafts[0]?.id ?? null,
        );
      })
      .catch(() => {
        if (active) setError("No se pudo cargar la cola de feedback.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const filtered = useMemo(
    () =>
      statusFilter === "all"
        ? drafts
        : drafts.filter((d) => d.status === statusFilter),
    [drafts, statusFilter],
  );

  const selected = useMemo(
    () => filtered.find((d) => d.id === selectedId) ?? filtered[0] ?? null,
    [filtered, selectedId],
  );

  async function handleExport() {
    try {
      const response = await fetch("/api/v1/evaluations/feedback/export", {
        cache: "no-store",
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      const blob = new Blob([JSON.stringify(data.cases, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "digemid-feedback-regression.json";
      a.click();
      URL.revokeObjectURL(url);
      setNotice(`Exportados ${data.count} casos aprobados (split: regression_feedback).`);
    } catch {
      setError("No se pudo exportar el conjunto de regresión.");
    }
  }

  return (
    <div className="flex flex-col gap-5">
      {error ? (
        <div className="rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm" role="alert">
          {error}
        </div>
      ) : null}
      {notice ? (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-foreground" role="status">
          {notice}
        </div>
      ) : null}

      {metrics ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          <MetricCard label="Borradores pendientes" value={String(metrics.pending_count)} />
          <MetricCard label="Casos aprobados" value={String(metrics.approved_count)} />
          <MetricCard label="Rechazados" value={String(metrics.rejected_count)} />
          <MetricCard
            label="Duplicados fusionados"
            value={`${metrics.duplicate_reports} (${pct(metrics.duplicate_rate)})`}
          />
          <MetricCard label="Tasa de aprobación" value={pct(metrics.approval_rate)} />
        </div>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {(Object.keys(STATUS_LABELS) as Array<keyof typeof STATUS_LABELS>).map((key) => (
            <button
              className={cn(
                "rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors",
                statusFilter === key
                  ? "border-foreground bg-foreground text-background"
                  : "border-border bg-card text-foreground hover:bg-muted",
              )}
              key={key}
              onClick={() => setStatusFilter(key)}
              type="button"
            >
              {STATUS_LABELS[key]}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2">
          <Button onClick={handleExport} size="sm" type="button" variant="outline">
            <DownloadIcon className="mr-1.5 size-3.5" aria-hidden="true" />
            Exportar aprobados JSON
          </Button>
          <Button onClick={() => void fetchQueue()} size="sm" type="button" variant="outline">
            <RefreshCwIcon className={cn("mr-1.5 size-3.5", loading && "animate-spin")} aria-hidden="true" />
            Actualizar
          </Button>
        </div>
      </div>

      {!loading && filtered.length === 0 ? (
        <div className="rounded-2xl border border-border bg-card p-8 text-center">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-muted-foreground">
            Cola vacía
          </p>
          <p className="mt-2 text-sm text-muted-foreground">
            Usa &ldquo;Reportar problema&rdquo; en cualquier respuesta de /chat para crear un borrador revisable.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.3fr)]">
          <div className="space-y-2">
            {filtered.map((draft) => (
              <button
                className={cn(
                  "w-full rounded-xl border p-3.5 text-left transition-colors",
                  selected?.id === draft.id
                    ? "border-foreground bg-card shadow-xs"
                    : "border-border bg-card/60 hover:bg-muted/50",
                )}
                key={draft.id}
                onClick={() => setSelectedId(draft.id)}
                type="button"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <span className="font-mono font-semibold text-foreground">
                    #{draft.id} · {FEEDBACK_REASON_LABELS[draft.reason_category]}
                  </span>
                  <div className="flex items-center gap-1.5">
                    {draft.report_count > 1 ? (
                      <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px]">
                        ×{draft.report_count}
                      </span>
                    ) : null}
                    <StatusPill status={draft.status} />
                  </div>
                </div>
                <p className="mt-1.5 line-clamp-2 text-xs font-medium text-foreground">
                  {draft.redacted_question}
                </p>
                {draft.promoted_case_id ? (
                  <p className="mt-1 font-mono text-[10px] text-emerald-700 dark:text-emerald-400">
                    {draft.promoted_case_id}
                  </p>
                ) : null}
              </button>
            ))}
          </div>

          {selected ? (
            <DraftAdjudicator
              draft={selected}
              key={`${selected.id}-${selected.updated_at ?? ""}`}
              onNotice={setNotice}
              onUpdated={() => void fetchQueue()}
            />
          ) : null}
        </div>
      )}
    </div>
  );
}

function DraftAdjudicator({
  draft,
  onNotice,
  onUpdated,
}: {
  draft: FeedbackDraft;
  onNotice: (message: string | null) => void;
  onUpdated: () => void;
}) {
  const [redactedQuestion, setRedactedQuestion] = useState(draft.redacted_question);
  const [caseCategory, setCaseCategory] = useState(draft.case_category);
  const [referenceAnswer, setReferenceAnswer] = useState(draft.reference_answer);
  const [expectedRefusal, setExpectedRefusal] = useState(draft.expected_refusal);
  const [sourcesText, setSourcesText] = useState(() =>
    formatSourcesInput(draft.expected_sources),
  );
  const [rejectionReason, setRejectionReason] = useState(draft.rejection_reason ?? "");
  const [saving, setSaving] = useState(false);
  const [replaying, setReplaying] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [replayEval, setReplayEval] = useState<FeedbackReplayEval | null>(null);

  async function submitAction(action: "save" | "approve" | "reject") {
    setSaving(true);
    setActionError(null);
    onNotice(null);
    try {
      const response = await fetch(`/api/v1/evaluations/feedback/${draft.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action,
          redacted_question: redactedQuestion,
          case_category: caseCategory,
          expected_refusal: expectedRefusal,
          expected_sources: parseSourcesInput(sourcesText),
          reference_answer: referenceAnswer,
          rejection_reason: action === "reject" ? rejectionReason : undefined,
        }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${response.status}`);
      }
      const data = await response.json();
      onNotice(
        action === "approve"
          ? `Caso promovido como ${data.draft.promoted_case_id} (split regression_feedback).`
          : action === "reject"
            ? `Borrador #${draft.id} marcado como rechazado.`
            : `Cambios guardados en borrador #${draft.id}.`,
      );
      onUpdated();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "No se pudo actualizar el borrador.");
    } finally {
      setSaving(false);
    }
  }

  async function handleReplay() {
    setReplaying(true);
    setActionError(null);
    try {
      const response = await fetch(`/api/v1/evaluations/feedback/${draft.id}/replay`, {
        method: "POST",
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const parsed = feedbackReplayResponseSchema.parse(await response.json());
      setReplayEval(parsed.evaluation);
    } catch {
      setActionError("No se pudo ejecutar el replay en vivo contra el pipeline activo.");
    } finally {
      setReplaying(false);
    }
  }

  return (
    <div className="space-y-4 rounded-2xl border border-border bg-card p-5">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
        <div>
          <p className="font-mono text-xs text-muted-foreground">
            Borrador #{draft.id} · {FEEDBACK_REASON_LABELS[draft.reason_category]} · ×{draft.report_count}
          </p>
          {draft.pii_redactions.length > 0 ? (
            <p className="mt-1 inline-flex items-center gap-1 text-[11px] text-amber-700 dark:text-amber-300">
              <ShieldAlertIcon className="size-3" aria-hidden="true" />
              PII redactado automáticamente: {draft.pii_redactions.join(", ")}
            </p>
          ) : null}
        </div>
        <StatusPill status={draft.status} />
      </div>

      {actionError ? (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive" role="alert">
          {actionError}
        </div>
      ) : null}

      <div className="space-y-1.5 rounded-xl border border-border bg-background/70 p-3 text-xs">
        <p className="text-[10px] font-semibold uppercase tracking-[0.15em] text-muted-foreground">
          Evidencia del fallo observado
        </p>
        <p className="whitespace-pre-wrap text-foreground">{draft.observed_answer}</p>
        {draft.observed_citations.length > 0 ? (
          <div className="flex flex-wrap gap-1.5 pt-1">
            {draft.observed_citations.map((cit, i) => (
              <span
                className="rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground"
                key={`${cit.label}-${i}`}
              >
                [{cit.label}] {cit.filename}
                {cit.page != null ? ` p.${cit.page}` : ""}
              </span>
            ))}
          </div>
        ) : null}
        {draft.user_comment ? (
          <p className="border-t border-border/60 pt-1.5 text-[11px] text-muted-foreground">
            Comentario del usuario: {draft.user_comment}
          </p>
        ) : null}
      </div>

      <div className="space-y-3 text-xs">
        <label className="flex flex-col gap-1 font-medium">
          Pregunta redactada (sin datos personales)
          <textarea
            className="min-h-16 rounded-lg border border-input bg-background p-2.5 text-xs text-foreground"
            onChange={(e) => setRedactedQuestion(e.target.value)}
            value={redactedQuestion}
          />
        </label>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1 font-medium">
            Categoría del caso
            <select
              className="h-9 rounded-lg border border-input bg-background px-2.5 text-xs text-foreground"
              onChange={(e) => setCaseCategory(e.target.value as FeedbackDraft["case_category"])}
              value={caseCategory}
            >
              <option value="standalone">Standalone</option>
              <option value="followup">Seguimiento</option>
              <option value="multi_medicine">Multimedicamento</option>
              <option value="out_of_domain">Fuera de dominio</option>
            </select>
          </label>
          <label className="flex items-center gap-2 self-end pb-2 font-medium">
            <input
              checked={expectedRefusal}
              onChange={(e) => setExpectedRefusal(e.target.checked)}
              type="checkbox"
            />
            Se espera rechazo (sin evidencia)
          </label>
        </div>

        <label className="flex flex-col gap-1 font-medium">
          Respuesta de referencia (gold)
          <textarea
            className="min-h-20 rounded-lg border border-input bg-background p-2.5 text-xs text-foreground"
            onChange={(e) => setReferenceAnswer(e.target.value)}
            placeholder="Escribe la respuesta esperada según los insertos oficiales de DIGEMID…"
            value={referenceAnswer}
          />
        </label>

        <label className="flex flex-col gap-1 font-medium">
          Páginas fuente esperadas (una por línea, ej. DICLOFENACO_SODICO_Gel.pdf:1)
          <textarea
            className="min-h-14 rounded-lg border border-input bg-background p-2.5 font-mono text-xs text-foreground"
            onChange={(e) => setSourcesText(e.target.value)}
            placeholder="DICLOFENACO_SODICO_Gel.pdf:1"
            value={sourcesText}
          />
        </label>

        <label className="flex flex-col gap-1 font-medium">
          Motivo de rechazo (solo si se rechaza el borrador)
          <input
            className="h-9 rounded-lg border border-input bg-background px-2.5 text-xs text-foreground"
            onChange={(e) => setRejectionReason(e.target.value)}
            placeholder="Ej. duplicado ya cubierto, pregunta fuera de alcance…"
            type="text"
            value={rejectionReason}
          />
        </label>
      </div>

      <div className="flex flex-wrap gap-2 pt-1">
        <Button disabled={saving} onClick={() => void submitAction("approve")} size="sm" type="button">
          <CheckCircle2Icon className="mr-1.5 size-3.5" aria-hidden="true" />
          Aprobar como caso dorado
        </Button>
        <Button disabled={saving} onClick={() => void submitAction("save")} size="sm" type="button" variant="outline">
          <SaveIcon className="mr-1.5 size-3.5" aria-hidden="true" />
          Guardar borrador
        </Button>
        <Button disabled={saving} onClick={() => void submitAction("reject")} size="sm" type="button" variant="outline">
          <XCircleIcon className="mr-1.5 size-3.5" aria-hidden="true" />
          Rechazar
        </Button>
        <Button disabled={replaying} onClick={() => void handleReplay()} size="sm" type="button" variant="outline">
          <PlayIcon className="mr-1.5 size-3.5" aria-hidden="true" />
          {replaying ? "Evaluando…" : "Reproducir / Evaluar ahora"}
        </Button>
      </div>

      {replayEval ? (
        <div className="space-y-2 rounded-xl border border-border bg-background p-3.5 text-xs">
          <div className="flex flex-wrap items-center gap-3 font-mono">
            <span>Fidelidad: <strong>{pct(replayEval.faithfulness)}</strong></span>
            <span>Precisión: <strong>{pct(replayEval.context_precision)}</strong></span>
            <span>Cobertura: <strong>{pct(replayEval.context_recall)}</strong></span>
            <span>Relevancia: <strong>{pct(replayEval.response_relevancy)}</strong></span>
            {replayEval.retrieval_ms != null ? (
              <span>Recup: <strong>{Math.round(replayEval.retrieval_ms)} ms</strong></span>
            ) : null}
          </div>
          <p className="whitespace-pre-wrap text-muted-foreground">{replayEval.generated_answer}</p>
        </div>
      ) : null}
    </div>
  );
}

function MetricCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-border bg-card p-3.5">
      <p className="text-[11px] text-muted-foreground">{label}</p>
      <p className="mt-1 font-mono text-lg font-semibold text-foreground">{value}</p>
    </div>
  );
}

function StatusPill({ status }: { status: FeedbackDraft["status"] }) {
  const styles = {
    draft: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
    approved: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
    rejected: "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300",
  }[status];
  const labels = { draft: "Borrador", approved: "Aprobado", rejected: "Rechazado" }[status];
  return (
    <span className={cn("rounded-md border px-1.5 py-0.5 text-[10px] font-semibold", styles)}>
      {labels}
    </span>
  );
}
