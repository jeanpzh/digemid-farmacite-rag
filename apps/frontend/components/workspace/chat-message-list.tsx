"use client";

import {
  ArrowRightIcon,
  CheckCircleIcon,
  FileTextIcon,
} from "@phosphor-icons/react";
import {
  AlertTriangleIcon,
  CheckCircle2Icon,
  ChevronDownIcon,
  ChevronRightIcon,
  ClockIcon,
  CoinsIcon,
  HelpCircleIcon,
  ShieldCheckIcon,
  ThumbsDownIcon,
  XCircleIcon,
} from "lucide-react";
import { useState } from "react";

import { ComparisonTableCard } from "@/components/workspace/comparison-table-card";
import type { ChatMessage } from "@/components/workspace/workspace-provider";
import {
  getAssistantCitations,
  getAssistantComparison,
  getAssistantMetrics,
  getAssistantSafety,
  getAssistantText,
  MarkdownCitationResponse,
} from "@/components/workspace/markdown-citation-response";
import {
  Conversation,
  ConversationContent,
  ConversationScrollButton,
} from "@/components/ai-elements/conversation";
import { Message, MessageContent, MessageResponse } from "@/components/ai-elements/message";
import { Reasoning, ReasoningTrigger } from "@/components/ai-elements/reasoning";
import {
  formatCostUsd,
  formatDurationMs,
  summarizeTurnMetrics,
} from "@/lib/turn-metrics";
import { cn } from "@/lib/utils";
import type { CitationVerificationState, CitationVerdictKind } from "@/lib/validation/citation-verification";
import {
  FEEDBACK_REASON_LABELS,
  feedbackSubmitResponseSchema,
  type FeedbackReason,
} from "@/lib/validation/feedback";
import type {
  Citation,
  RetrievalStatus,
  SafetyTriage,
  TurnMetrics,
} from "@/lib/validation/rag-stream";
import type { TurnEvalState } from "@/lib/validation/ragas";
import { getCitationDocumentType } from "@/lib/workspace-view-model";

export function ChatMessageList({
  activeCitationId,
  activeMessageId,
  citationVerifications,
  error,
  messages,
  onCitationClick,
  onRetry,
  retrievalStatus,
  turnEvaluations,
}: {
  activeCitationId: string | null;
  activeMessageId: string | null;
  citationVerifications?: Record<string, CitationVerificationState>;
  error?: string;
  messages: ChatMessage[];
  onCitationClick: (
    citation: Citation,
    citations: Citation[],
    messageId: string,
  ) => void;
  onRetry?: () => void;
  retrievalStatus: RetrievalStatus | null;
  turnEvaluations?: Record<string, TurnEvalState>;
}) {
  return (
    <Conversation aria-label="Conversación" className="h-full min-h-0 flex-1">
      <ConversationContent className="mx-auto w-full max-w-none gap-7 px-5 pt-7 pb-8 md:px-8 md:pt-8">
        {messages.map((message, messageIndex) => (
          <Message
            key={message.id}
            from={message.role}
            className={cn(
              "reveal-on-load",
              message.role === "user"
                ? "ml-0 max-w-full"
                : "max-w-full",
            )}
          >
            {message.role === "user" ? (
              <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                Pregunta
              </p>
            ) : null}
            <MessageContent
              className={cn(
                "text-[0.95rem] leading-7",
                message.role === "user"
                  ? "group-[.is-user]:w-full group-[.is-user]:rounded-xl group-[.is-user]:border group-[.is-user]:border-border group-[.is-user]:bg-card group-[.is-user]:px-5 group-[.is-user]:py-4 group-[.is-user]:font-editorial group-[.is-user]:text-lg group-[.is-user]:leading-7 group-[.is-user]:shadow-sm"
                  : "group-[.is-assistant]:w-full",
              )}
            >
              {message.role === "assistant" &&
              messageIndex === messages.length - 1 &&
              retrievalStatus ? (
                <Reasoning
                  defaultOpen={retrievalStatus.state === "active"}
                  isStreaming={retrievalStatus.state === "active"}
                >
                  <ReasoningTrigger
                    getThinkingMessage={() => retrievalStatus.label}
                  />
                </Reasoning>
              ) : null}
              {message.role === "assistant" ? (
                <AssistantParts
                  activeCitationId={activeCitationId}
                  active={activeMessageId === message.id}
                  citationVerification={citationVerifications?.[message.id]}
                  evaluation={turnEvaluations?.[message.id]}
                  message={message}
                  isRetrieving={retrievalStatus?.state === "active"}
                  onCitationClick={onCitationClick}
                  question={getPriorUserQuestion(messages, messageIndex)}
                />
              ) : (
                message.parts.map((part, index) =>
                  part.type === "text" ? (
                    <MessageResponse key={`${message.id}-${index}`}>
                      {part.text}
                    </MessageResponse>
                  ) : null,
                )
              )}
            </MessageContent>
          </Message>
        ))}
        {error ? (
          <div className="flex items-center justify-between gap-4 rounded-2xl bg-destructive/8 px-4 py-3 text-sm text-destructive ring-1 ring-destructive/15" role="alert">
            <span>{error}</span>
            {onRetry ? (
              <button
                className="shrink-0 rounded-md px-2 py-1 font-medium underline underline-offset-4 hover:bg-destructive/10"
                onClick={onRetry}
                type="button"
              >
                Reintentar
              </button>
            ) : null}
          </div>
        ) : null}
        {retrievalStatus && messages.at(-1)?.role !== "assistant" ? (
          <Message from="assistant" key="retrieval-status">
            <MessageContent>
              <Reasoning
                defaultOpen={retrievalStatus.state === "active"}
                isStreaming={retrievalStatus.state === "active"}
              >
                <ReasoningTrigger
                  getThinkingMessage={() => retrievalStatus.label}
                />
              </Reasoning>
            </MessageContent>
          </Message>
        ) : null}
      </ConversationContent>
      <ConversationScrollButton />
    </Conversation>
  );
}

function getPriorUserQuestion(messages: ChatMessage[], index: number): string {
  for (let i = index - 1; i >= 0; i -= 1) {
    if (messages[i].role === "user") {
      return messages[i].parts
        .filter((part) => part.type === "text")
        .map((part) => part.text)
        .join("")
        .trim();
    }
  }
  return "";
}

function AssistantParts({
  active,
  activeCitationId,
  citationVerification,
  evaluation,
  message,
  isRetrieving,
  onCitationClick,
  question,
}: {
  active: boolean;
  activeCitationId: string | null;
  citationVerification?: CitationVerificationState;
  evaluation?: TurnEvalState;
  isRetrieving: boolean;
  message: ChatMessage;
  onCitationClick: (
    citation: Citation,
    citations: Citation[],
    messageId: string,
  ) => void;
  question: string;
}) {
  const citations = getAssistantCitations(message.parts);
  const comparison = getAssistantComparison(message.parts);
  const metrics = getAssistantMetrics(message.parts);
  const safety = getAssistantSafety(message.parts);
  const text = getAssistantText(message.parts);
  const isStreaming = message.parts.some(
    (part) => part.type === "text" && part.state === "streaming",
  );
  const isPending = isRetrieving || isStreaming;

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between gap-4 border-b border-border pb-3">
        <h2 className="font-editorial text-[1.55rem] font-semibold tracking-[-0.025em] text-foreground">
          {safety?.level === "urgent"
            ? "Orientación de emergencia"
            : isPending
              ? "Generando respuesta"
              : comparison
                ? "Comparación verificada"
                : "Respuesta verificada"}
        </h2>
        {!isPending && citations.length ? (
          <span className="inline-flex min-h-8 shrink-0 items-center gap-1.5 rounded-lg border border-brand-accent/30 bg-brand-accent/10 px-2.5 text-[11px] font-medium text-foreground">
            <CheckCircleIcon className="size-4" weight="regular" aria-hidden="true" />
            Verificado
          </span>
        ) : null}
      </div>
      {safety ? <SafetyTriageBanner safety={safety} /> : null}
      <MarkdownCitationResponse
        activeCitationId={activeCitationId}
        active={active}
        citations={citations}
        className="font-editorial text-[1.08rem] leading-8 text-foreground [&_p]:my-0"
        isStreaming={isStreaming}
        onCitationClick={onCitationClick}
        messageId={message.id}
        text={text}
      />
      {comparison ? (
        <ComparisonTableCard
          active={active}
          activeCitationId={activeCitationId}
          citations={citations}
          comparison={comparison}
          messageId={message.id}
          onCitationClick={onCitationClick}
        />
      ) : null}
      {!isStreaming && metrics ? <TurnMetricsBar metrics={metrics} /> : null}
      {!isStreaming && citationVerification ? (
        <CitationVerificationBadge
          citations={citations}
          messageId={message.id}
          onCitationClick={onCitationClick}
          verification={citationVerification}
        />
      ) : null}
      {evaluation ? <TurnEvaluationBadge evaluation={evaluation} /> : null}
      {!isPending && text && question ? (
        <TurnFeedbackControl
          answer={text}
          citations={citations}
          question={question}
          turnId={message.id}
        />
      ) : null}
      {!isStreaming && citations.length ? (
        <CitationSummary
          activeCitationId={activeCitationId}
          citations={citations}
          messageId={message.id}
          onCitationClick={onCitationClick}
        />
      ) : null}
    </div>
  );
}

function SafetyTriageBanner({ safety }: { safety: SafetyTriage }) {
  const isUrgent = safety.level === "urgent";
  return (
    <div
      className={cn(
        "rounded-xl border p-4 text-sm",
        isUrgent
          ? "border-rose-500/45 bg-rose-500/10 text-foreground"
          : "border-amber-500/40 bg-amber-500/10 text-foreground",
      )}
      role={isUrgent ? "alert" : "status"}
    >
      <div className="flex items-start gap-2.5">
        <AlertTriangleIcon
          className={cn(
            "mt-0.5 size-4 shrink-0",
            isUrgent
              ? "text-rose-600 dark:text-rose-400"
              : "text-amber-600 dark:text-amber-400",
          )}
          aria-hidden="true"
        />
        <div className="min-w-0 space-y-2">
          <p className="font-semibold">{safety.title}</p>
          <p className="text-xs leading-relaxed text-muted-foreground">
            {safety.message}
          </p>
          {safety.emergency_contacts.length > 0 ? (
            <div className="flex flex-wrap gap-2 pt-1">
              {safety.emergency_contacts.map((contact) => (
                <span
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/35 bg-background/80 px-2.5 py-1 text-xs font-medium"
                  key={contact.number}
                >
                  <span>{contact.label}:</span>
                  <strong className="font-mono text-rose-700 dark:text-rose-300">
                    {contact.number}
                  </strong>
                </span>
              ))}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function TurnMetricsBar({ metrics }: { metrics: TurnMetrics }) {
  const [expanded, setExpanded] = useState(false);
  const summary = summarizeTurnMetrics(metrics);
  const isMedicineCard = metrics.answer_source === "medicine_card";
  const isComparison = metrics.answer_source === "comparison";
  const cacheLabel =
    metrics.cache_status === "exact_hit"
      ? "Caché exacta"
      : metrics.cache_status === "semantic_hit"
        ? "Caché semántica"
        : null;

  return (
    <div className="rounded-xl border border-border bg-card/70">
      <button
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-3 px-3.5 py-2 text-left text-xs transition-colors hover:bg-muted/60"
        onClick={() => setExpanded((prev) => !prev)}
        type="button"
      >
        <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-muted-foreground">
          {isMedicineCard ? (
            <span className="rounded-md border border-sky-500/35 bg-sky-500/10 px-1.5 py-0.5 text-[10px] font-semibold text-sky-700 dark:text-sky-300">
              Ficha verificada
            </span>
          ) : null}
          {isComparison ? (
            <span className="rounded-md border border-indigo-500/35 bg-indigo-500/10 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700 dark:text-indigo-300">
              Comparación verificada
            </span>
          ) : null}
          {metrics.language === "quz" ? (
            <span className="rounded-md border border-violet-500/35 bg-violet-500/10 px-1.5 py-0.5 text-[10px] font-semibold text-violet-700 dark:text-violet-300">
              Quechua Sureño
            </span>
          ) : null}
          {metrics.reading_level === "plain" ? (
            <span className="rounded-md border border-teal-500/35 bg-teal-500/10 px-1.5 py-0.5 text-[10px] font-semibold text-teal-700 dark:text-teal-300">
              Lenguaje sencillo
            </span>
          ) : null}
          {cacheLabel ? (
            <span className="rounded-md border border-emerald-500/35 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
              {cacheLabel}
            </span>
          ) : null}
          <span className="inline-flex items-center gap-1 font-medium text-foreground">
            <ClockIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
            TTFT <strong className="font-mono">{formatDurationMs(summary.firstTokenMs)}</strong>
          </span>
          <span aria-hidden="true" className="text-border">·</span>
          <span>
            Total <strong className="font-mono text-foreground">{formatDurationMs(summary.totalMs)}</strong>
          </span>
          {summary.totalTokens != null ? (
            <>
              <span aria-hidden="true" className="text-border">·</span>
              <span className="font-mono">{summary.totalTokens.toLocaleString("es-PE")} tok</span>
            </>
          ) : null}
          <span aria-hidden="true" className="text-border">·</span>
          <span className="inline-flex items-center gap-1">
            <CoinsIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
            <strong className="font-mono text-foreground">
              {formatCostUsd(metrics.estimated_cost_usd)}
            </strong>
          </span>
        </span>
        {expanded ? (
          <ChevronDownIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        ) : (
          <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        )}
      </button>

      {expanded ? (
        <div className="grid grid-cols-1 gap-4 border-t border-border px-3.5 py-3 text-xs sm:grid-cols-2">
          <div className="space-y-1.5">
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
              Latencia por etapa
            </p>
            <dl className="space-y-1">
              {summary.stageRows.map((row) => (
                <div className="flex items-center justify-between gap-2" key={row.key}>
                  <dt className="text-muted-foreground">{row.label}</dt>
                  <dd className="font-mono font-medium text-foreground">
                    {formatDurationMs(row.ms)}
                  </dd>
                </div>
              ))}
              {summary.firstTokenMs != null ? (
                <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-1">
                  <dt className="text-muted-foreground">Primer token (TTFT)</dt>
                  <dd className="font-mono font-medium text-foreground">
                    {formatDurationMs(summary.firstTokenMs)}
                  </dd>
                </div>
              ) : null}
            </dl>
            {metrics.rewritten_query ? (
              <div className="mt-2 rounded-lg border border-border/70 bg-muted/40 px-2.5 py-1.5 text-[11px] text-muted-foreground">
                <span className="font-semibold text-foreground">Consulta ES usada:</span>{" "}
                {metrics.rewritten_query}
              </div>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
              Tokens y costo estimado
            </p>
            {metrics.usage.length > 0 ? (
              <ul className="space-y-1.5">
                {metrics.usage.map((item, idx) => (
                  <li
                    className="flex items-center justify-between gap-2"
                    key={`${item.stage}-${idx}`}
                  >
                    <span className="min-w-0 truncate text-muted-foreground">
                      <span className="font-medium text-foreground">
                        {item.stage === "router"
                          ? "Enrutador"
                          : item.stage === "rerank"
                            ? "Reranking"
                            : item.stage === "triage"
                              ? "Triaje"
                              : "Respuesta"}
                      </span>{" "}
                      <span className="font-mono text-[10px]">({item.model})</span>
                    </span>
                    <span className="shrink-0 font-mono text-[11px] text-foreground">
                      {item.requests != null
                        ? `${item.requests} ${item.requests === 1 ? "consulta" : "consultas"}`
                        : `${item.input_tokens ?? "—"} in / ${item.output_tokens ?? "—"} out`}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-muted-foreground">Sin llamadas a modelos registradas.</p>
            )}
            <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-1">
              <span className="text-muted-foreground">
                Costo estimado{metrics.pricing_date ? ` (${metrics.pricing_date})` : ""}
              </span>
              <span className="font-mono font-semibold text-foreground">
                {formatCostUsd(metrics.estimated_cost_usd)}
              </span>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

const VERDICT_META: Record<
  CitationVerdictKind,
  { label: string; badgeClass: string }
> = {
  supported: {
    label: "Respaldada",
    badgeClass:
      "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  },
  contradicted: {
    label: "Contradice la cita",
    badgeClass:
      "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300",
  },
  insufficient_evidence: {
    label: "Sin soporte en la página citada",
    badgeClass:
      "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
  },
  missing_citation: {
    label: "Sin etiqueta de cita",
    badgeClass:
      "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
  },
  unknown_citation: {
    label: "Cita inexistente",
    badgeClass:
      "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300",
  },
  unchecked: {
    label: "Sin verificar",
    badgeClass: "border-border bg-muted text-muted-foreground",
  },
};

function CitationVerificationBadge({
  citations,
  messageId,
  onCitationClick,
  verification,
}: {
  citations: Citation[];
  messageId: string;
  onCitationClick: (
    citation: Citation,
    citations: Citation[],
    messageId: string,
  ) => void;
  verification: CitationVerificationState;
}) {
  const [expanded, setExpanded] = useState(false);

  if (verification.status === "loading") {
    return (
      <div className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs text-muted-foreground">
        <span className="size-1.5 animate-pulse rounded-full bg-brand-accent" />
        Verificando cada afirmación contra su página citada…
      </div>
    );
  }

  if (verification.status === "error") {
    return (
      <div className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs text-muted-foreground">
        <HelpCircleIcon className="size-3.5 shrink-0" aria-hidden="true" />
        {verification.message}
      </div>
    );
  }

  const report = verification.data;
  if (report.claims.length === 0) return null;

  const hasFlags = report.flagged_count > 0;
  const hasUnchecked = report.unchecked_count > 0;
  const citationByLabel = new Map(citations.map((c) => [c.label, c]));
  const precisionPct =
    report.attribution_precision != null
      ? `${Math.round(report.attribution_precision * 100)}%`
      : null;

  return (
    <div
      className={cn(
        "rounded-xl border bg-card/80",
        hasFlags ? "border-amber-500/40" : "border-border",
      )}
    >
      <button
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-xs transition-colors hover:bg-muted/60"
        onClick={() => setExpanded((prev) => !prev)}
        type="button"
      >
        <span className="flex flex-wrap items-center gap-2 font-medium text-foreground">
          {hasFlags ? (
            <AlertTriangleIcon
              className="size-3.5 shrink-0 text-amber-600 dark:text-amber-400"
              aria-hidden="true"
            />
          ) : (
            <ShieldCheckIcon
              className="size-3.5 shrink-0 text-emerald-700 dark:text-emerald-400"
              aria-hidden="true"
            />
          )}
          <span>
            {hasFlags
              ? `${report.flagged_count} ${report.flagged_count === 1 ? "afirmación requiere" : "afirmaciones requieren"} revisión de cita`
              : "Citas verificadas por afirmación"}
          </span>
          <span aria-hidden="true" className="text-border">·</span>
          <span className="text-muted-foreground">
            {report.supported_count}/{report.claims.length} respaldadas
          </span>
          {precisionPct ? (
            <>
              <span aria-hidden="true" className="text-border">·</span>
              <span className="font-mono text-muted-foreground">
                Atribución {precisionPct}
              </span>
            </>
          ) : null}
          {hasUnchecked ? (
            <>
              <span aria-hidden="true" className="text-border">·</span>
              <span className="text-muted-foreground">
                {report.unchecked_count} sin verificar
              </span>
            </>
          ) : null}
        </span>
        {expanded ? (
          <ChevronDownIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        ) : (
          <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        )}
      </button>

      {expanded ? (
        <div className="space-y-2.5 border-t border-border px-3.5 py-3">
          {report.claims.map((claim, idx) => {
            const meta = VERDICT_META[claim.verdict];
            const suggestedCitation = claim.suggested_label
              ? citationByLabel.get(claim.suggested_label)
              : undefined;
            return (
              <div
                className="space-y-1 rounded-lg border border-border/70 bg-background/70 p-2.5 text-xs"
                key={`claim-verdict-${idx}-${claim.start}`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span
                    className={cn(
                      "inline-flex items-center rounded-md border px-1.5 py-0.5 text-[10px] font-semibold",
                      meta.badgeClass,
                    )}
                  >
                    {meta.label}
                  </span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {claim.cited_labels.map((label) => {
                      const target = citationByLabel.get(label);
                      return target ? (
                        <button
                          className="rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[10px] text-foreground transition-colors hover:bg-muted"
                          key={label}
                          onClick={() => onCitationClick(target, citations, messageId)}
                          type="button"
                        >
                          [{label}] p.{target.location.page}
                        </button>
                      ) : (
                        <span
                          className="rounded border border-rose-500/30 bg-rose-500/10 px-1.5 py-0.5 font-mono text-[10px] text-rose-700 dark:text-rose-300"
                          key={label}
                        >
                          [{label}]
                        </span>
                      );
                    })}
                    {suggestedCitation ? (
                      <button
                        className="rounded border border-brand-accent/40 bg-brand-accent/10 px-1.5 py-0.5 font-mono text-[10px] text-foreground transition-colors hover:bg-brand-accent/20"
                        onClick={() =>
                          onCitationClick(suggestedCitation, citations, messageId)
                        }
                        type="button"
                      >
                        Posible fuente: [{suggestedCitation.label}] p.
                        {suggestedCitation.location.page}
                      </button>
                    ) : null}
                  </div>
                </div>
                <p className="font-medium text-foreground">{claim.claim}</p>
                <p className="text-[11px] text-muted-foreground">{claim.reason}</p>
              </div>
            );
          })}
          <p className="font-mono text-[10px] text-muted-foreground">
            Verificado en {formatDurationMs(report.latency_ms)}
            {report.judge_model ? ` · ${report.judge_model}` : ""}
          </p>
        </div>
      ) : null}
    </div>
  );
}

function TurnEvaluationBadge({ evaluation }: { evaluation: TurnEvalState }) {
  const [expanded, setExpanded] = useState(false);

  if (evaluation.status === "loading") {
    return (
      <div className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs text-muted-foreground">
        <span className="size-1.5 animate-pulse rounded-full bg-brand-accent" />
        Evaluando fidelidad con RAGAS…
      </div>
    );
  }

  if (evaluation.status === "error") {
    return (
      <div className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs text-muted-foreground">
        {evaluation.message}
      </div>
    );
  }

  const { faithfulness, response_relevancy: relevancy, claims, judge_model: judgeModel } =
    evaluation.data;
  const fPct = faithfulness != null ? `${Math.round(faithfulness * 100)}%` : "—";
  const rPct = relevancy != null ? `${Math.round(relevancy * 100)}%` : "—";

  return (
    <div className="rounded-xl border border-border bg-card/80">
      <button
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-xs transition-colors hover:bg-muted/60"
        onClick={() => setExpanded((prev) => !prev)}
        type="button"
      >
        <span className="flex flex-wrap items-center gap-2 font-medium text-foreground">
          <span className="rounded bg-foreground px-1.5 py-0.5 font-mono text-[10px] font-semibold text-background">
            RAGAS
          </span>
          <span>
            Fidelidad <strong>{fPct}</strong>
          </span>
          <span aria-hidden="true" className="text-border">·</span>
          <span>
            Relevancia <strong>{rPct}</strong>
          </span>
          {claims.length > 0 ? (
            <>
              <span aria-hidden="true" className="text-border">·</span>
              <span className="text-muted-foreground">
                {claims.filter((c) => c.supported).length}/{claims.length} afirmaciones
              </span>
            </>
          ) : null}
        </span>
        {claims.length > 0 ? (
          expanded ? (
            <ChevronDownIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          ) : (
            <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          )
        ) : null}
      </button>
      {expanded && claims.length > 0 ? (
        <div className="space-y-1.5 border-t border-border px-3.5 py-3">
          {claims.map((claim, idx) => (
            <div className="flex items-start gap-2 text-xs" key={`live-claim-${idx}`}>
              {claim.supported ? (
                <CheckCircle2Icon className="mt-0.5 size-3.5 shrink-0 text-emerald-700 dark:text-emerald-400" aria-hidden="true" />
              ) : (
                <XCircleIcon className="mt-0.5 size-3.5 shrink-0 text-rose-700 dark:text-rose-400" aria-hidden="true" />
              )}
              <div className="min-w-0">
                <p className="font-medium text-foreground">{claim.claim}</p>
                <p className="text-[11px] text-muted-foreground">{claim.reason}</p>
              </div>
            </div>
          ))}
          {judgeModel ? (
            <p className="pt-1 font-mono text-[10px] text-muted-foreground">
              Juez: {judgeModel}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function TurnFeedbackControl({
  answer,
  citations,
  question,
  turnId,
}: {
  answer: string;
  citations: Citation[];
  question: string;
  turnId: string;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState<FeedbackReason>("wrong_source");
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState<{
    draftId: number;
    merged: boolean;
  } | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);

  if (submitted) {
    return (
      <div className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs text-foreground">
        <CheckCircle2Icon className="size-3.5 text-emerald-700 dark:text-emerald-400" aria-hidden="true" />
        <span>
          Reporte enviado a /evals · Borrador #{submitted.draftId}
          {submitted.merged ? " (fusionado con reporte similar)" : ""}
        </span>
      </div>
    );
  }

  async function handleSubmit() {
    setSubmitting(true);
    setSubmitError(null);
    try {
      const response = await fetch("/api/v1/evaluations/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          turn_id: turnId,
          reason_category: reason,
          question,
          observed_answer: answer,
          observed_citations: citations.map((c) => ({
            label: c.label,
            chunk_id: c.source.chunkId,
            document_id: c.source.documentId,
            document_version: c.source.documentVersion,
            filename: c.source.filename,
            page: c.location.page,
          })),
          user_comment: comment.trim(),
        }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const parsed = feedbackSubmitResponseSchema.parse(await response.json());
      setSubmitted({
        draftId: parsed.draft.id,
        merged: parsed.merged_duplicate,
      });
      setOpen(false);
    } catch {
      setSubmitError("No se pudo registrar el reporte. Inténtalo nuevamente.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-2">
      <button
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card/70 px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        onClick={() => setOpen((prev) => !prev)}
        type="button"
      >
        <ThumbsDownIcon className="size-3.5" aria-hidden="true" />
        <span>Reportar problema</span>
      </button>

      {open ? (
        <div className="space-y-3 rounded-xl border border-border bg-card p-3.5 text-xs">
          <p className="font-medium text-foreground">
            ¿Qué falló en esta respuesta? Se enviará a la cola de revisión en /evals.
          </p>
          <div className="flex flex-wrap gap-1.5">
            {(Object.keys(FEEDBACK_REASON_LABELS) as FeedbackReason[]).map((key) => (
              <button
                className={cn(
                  "rounded-lg border px-2.5 py-1 text-[11px] font-medium transition-colors",
                  reason === key
                    ? "border-foreground bg-foreground text-background"
                    : "border-border bg-background text-foreground hover:bg-muted",
                )}
                key={key}
                onClick={() => setReason(key)}
                type="button"
              >
                {FEEDBACK_REASON_LABELS[key]}
              </button>
            ))}
          </div>
          <textarea
            className="min-h-14 w-full rounded-lg border border-input bg-background p-2 text-xs text-foreground"
            onChange={(e) => setComment(e.target.value)}
            placeholder="Nota opcional (no incluyas DNI, teléfono ni datos personales)…"
            value={comment}
          />
          {submitError ? (
            <p className="text-destructive" role="alert">
              {submitError}
            </p>
          ) : null}
          <div className="flex items-center gap-2">
            <button
              className="rounded-lg bg-foreground px-3 py-1.5 font-medium text-background disabled:opacity-50"
              disabled={submitting}
              onClick={() => void handleSubmit()}
              type="button"
            >
              {submitting ? "Enviando…" : "Enviar a revisión"}
            </button>
            <button
              className="rounded-lg border border-border px-3 py-1.5 text-muted-foreground hover:bg-muted"
              onClick={() => setOpen(false)}
              type="button"
            >
              Cancelar
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function CitationSummary({
  activeCitationId,
  citations,
  messageId,
  onCitationClick,
}: {
  activeCitationId: string | null;
  citations: Citation[];
  messageId: string;
  onCitationClick: (
    citation: Citation,
    citations: Citation[],
    messageId: string,
  ) => void;
}) {
  return (
    <section aria-label="Fuentes oficiales" className="border-t border-border pt-4">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h3 className="font-editorial text-base font-semibold text-foreground">
            {citations.length} fuentes oficiales
          </h3>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            Documentos utilizados para verificar la respuesta.
          </p>
        </div>
        <button
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent"
          onClick={() => onCitationClick(citations[0], citations, messageId)}
          type="button"
        >
          Ver las {citations.length} fuentes
          <ArrowRightIcon className="size-3.5" aria-hidden="true" />
        </button>
      </div>
      <div className="mt-3 divide-y divide-border border-y border-border">
        {citations.slice(0, 3).map((citation) => {
          const selected = citation.id === activeCitationId;
          const totalPages = citation.location.totalPages;
          return (
            <button
              aria-current={selected ? "true" : undefined}
              className={cn(
                "group/source flex min-h-14 w-full items-center gap-3 px-1 py-2.5 text-left transition-colors hover:bg-muted/55 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-brand-accent",
                selected && "bg-brand-accent/8",
              )}
              key={citation.id}
              onClick={() => onCitationClick(citation, citations, messageId)}
              type="button"
            >
              <span className="flex size-7 shrink-0 items-center justify-center rounded-md border border-brand-accent/45 bg-brand-accent/6 text-[11px] font-semibold text-brand-accent">
                {citation.label.replace(/^S/, "")}
              </span>
              <FileTextIcon className="size-4 shrink-0 text-muted-foreground" weight="regular" aria-hidden="true" />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-xs font-semibold text-foreground">
                  {citation.source.filename}
                </span>
                <span className="mt-0.5 block text-[10px] text-muted-foreground">
                  {getCitationDocumentType(citation.source.filename)} · Página {citation.location.pageLabel ?? citation.location.page}
                  {totalPages ? ` de ${totalPages}` : ""}
                </span>
              </span>
              <ArrowRightIcon className="size-3.5 shrink-0 text-muted-foreground transition-transform group-hover/source:translate-x-0.5" aria-hidden="true" />
            </button>
          );
        })}
      </div>
    </section>
  );
}
