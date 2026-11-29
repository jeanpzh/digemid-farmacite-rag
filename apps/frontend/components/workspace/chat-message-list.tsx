"use client";

import {
  ArrowRightIcon,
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
  PhoneIcon,
  ShieldCheckIcon,
  SquareIcon,
  Volume2Icon,
  ThumbsDownIcon,
  XCircleIcon,
} from "lucide-react";
import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { useAnswerPlayback } from "@/hooks/use-answer-playback";

import type { CitationFlag } from "@/components/workspace/citation-part";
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
import type {
  CitationVerdictKind,
  CitationVerificationReport,
  CitationVerificationState,
} from "@/lib/validation/citation-verification";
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
import {
  annotateFlaggedMarkers,
  getAnswerTrustStatus,
  isFlaggedVerdict,
  type AnswerTrustStatus,
} from "@/lib/verification-status";
import { getCitationDocumentType } from "@/lib/workspace-view-model";

export function ChatMessageList({
  activeCitationId,
  activeMessageId,
  citationVerifications,
  error,
  isLoading,
  messages,
  onCitationClick,
  onRetry,
  retrievalStatus,
  turnEvaluations,
  voiceEnabled,
}: {
  activeCitationId: string | null;
  activeMessageId: string | null;
  citationVerifications?: Record<string, CitationVerificationState>;
  error?: string;
  isLoading: boolean;
  messages: ChatMessage[];
  onCitationClick: (
    citation: Citation,
    citations: Citation[],
    messageId: string,
  ) => void;
  onRetry?: () => void;
  retrievalStatus: RetrievalStatus | null;
  turnEvaluations?: Record<string, TurnEvalState>;
  voiceEnabled: boolean;
}) {
  const playback = useAnswerPlayback();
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
              retrievalStatus &&
              getAssistantSafety(message.parts)?.level !== "urgent" ? (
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
                  playback={playback}
                  voiceEnabled={voiceEnabled && !(messageIndex === messages.length - 1 && (isLoading || error))}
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
  playback,
  voiceEnabled,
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
  playback: ReturnType<typeof useAnswerPlayback>;
  voiceEnabled: boolean;
}) {
  const [verificationOpen, setVerificationOpen] = useState<boolean | null>(null);
  const citations = getAssistantCitations(message.parts);
  const comparison = getAssistantComparison(message.parts);
  const metrics = getAssistantMetrics(message.parts);
  const safety = getAssistantSafety(message.parts);
  const text = getAssistantText(message.parts);
  const isStreaming = message.parts.some(
    (part) => part.type === "text" && part.state === "streaming",
  );
  const isPending = isRetrieving || isStreaming;
  const isUrgent = safety?.level === "urgent";
  const trust = getAnswerTrustStatus(citations.length, citationVerification);
  const playing = playback.playingId === message.id;
  const voiceUnavailable = metrics?.language === "quz"
    ? "La lectura por voz no está disponible en quechua."
    : trust.kind === "checking"
      ? "Audio disponible al completar la verificación de citas."
      : ["flagged", "partial", "unavailable"].includes(trust.kind)
        ? "La lectura por voz requiere una verificación de citas completa y sin alertas."
        : null;
  const report =
    !isStreaming && citationVerification?.status === "ready"
      ? citationVerification.data
      : null;
  const displayText = report
    ? annotateFlaggedMarkers(
        text,
        report.claims,
        new Set(citations.map((citation) => citation.label)),
      )
    : text;
  const citationFlags = new Map<number, CitationFlag>();
  report?.claims.forEach((claim, index) => {
    if (isFlaggedVerdict(claim.verdict)) {
      citationFlags.set(index, {
        label: VERDICT_META[claim.verdict].label,
        reason: claim.reason,
      });
    }
  });
  // An ambiguous medicine-card lookup replies with a clarifying question and
  // no citations (chat.py); that is not an unsourced answer.
  const isClarification =
    citations.length === 0 && metrics?.answer_source === "medicine_card";
  const verificationExpanded = verificationOpen ?? trust.kind === "flagged";
  const verificationPanelId = `verification-${message.id}`;
  const noun = comparison ? "Comparación" : "Respuesta";
  const heading = isUrgent
    ? "Orientación de emergencia"
    : isPending
      ? "Generando respuesta"
      : isClarification
        ? "Precise la presentación"
        : trust.kind === "verified"
        ? `${noun} verificada`
        : trust.kind === "no-sources"
          ? `${noun} sin fuentes citadas`
          : `${noun} con fuentes`;

  function reviewFlaggedClaims() {
    setVerificationOpen(true);
    window.requestAnimationFrame(() => {
      document
        .getElementById(verificationPanelId)
        ?.scrollIntoView({
          behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
            ? "auto"
            : "smooth",
          block: "nearest",
        });
    });
  }

  return (
    <div className="space-y-5">
      {isUrgent && safety ? <SafetyTriageBanner safety={safety} /> : null}
      <div className="space-y-2 border-b border-border pb-3">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <h2 className="font-editorial text-[1.55rem] font-semibold tracking-[-0.025em] text-foreground">
            {heading}
          </h2>
          {!isPending && !isUrgent && !isClarification ? (
            <AnswerTrustChip
              controlsId={verificationPanelId}
              onReview={reviewFlaggedClaims}
              status={trust}
            />
          ) : null}
        </div>
        {!isPending && metrics ? <AnswerProvenance metrics={metrics} /> : null}
        {voiceEnabled && !isStreaming && text.trim() ? (
          voiceUnavailable ? (
            <p className="text-xs text-muted-foreground">{voiceUnavailable}</p>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                aria-pressed={playing}
                onClick={() => {
                  if (playing) playback.stop();
                  else {
                    const spokenAnswer = safety?.level === "caution" ? `${safety.message} ${text}` : text;
                    void playback.play(message.id, spokenAnswer, isUrgent);
                  }
                }}
                size="xs"
                type="button"
                variant="outline"
              >
                {playing ? <SquareIcon aria-hidden="true" /> : <Volume2Icon aria-hidden="true" />}
                {playing ? "Detener audio" : "Escuchar respuesta"}
              </Button>
              {playing && playback.loading && <span className="text-xs text-muted-foreground" role="status">Preparando audio…</span>}
              {playback.error?.id === message.id && (
                <span className="text-xs text-destructive" role="alert">{playback.error.message}</span>
              )}
            </div>
          )
        ) : null}
      </div>
      {safety && !isUrgent ? <SafetyTriageBanner safety={safety} /> : null}
      <MarkdownCitationResponse
        activeCitationId={activeCitationId}
        active={active}
        citationFlags={citationFlags}
        citations={citations}
        className="font-editorial text-[1.08rem] leading-8 text-foreground [&_p]:my-0"
        isStreaming={isStreaming}
        onCitationClick={onCitationClick}
        messageId={message.id}
        text={displayText}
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
      {report ? (
        <CitationVerificationPanel
          citations={citations}
          expanded={verificationExpanded}
          id={verificationPanelId}
          messageId={message.id}
          onCitationClick={onCitationClick}
          onExpandedChange={setVerificationOpen}
          report={report}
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
      {!isPending && text && question ? (
        <TurnFeedbackControl
          answer={text}
          citations={citations}
          question={question}
          turnId={message.id}
        />
      ) : null}
      {evaluation ? <TurnEvaluationBadge evaluation={evaluation} /> : null}
      {!isStreaming && metrics ? <TurnMetricsBar metrics={metrics} /> : null}
    </div>
  );
}

const chipBase =
  "inline-flex min-h-8 shrink-0 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium";

function AnswerTrustChip({
  controlsId,
  onReview,
  status,
}: {
  controlsId: string;
  onReview: () => void;
  status: AnswerTrustStatus;
}) {
  let chip: ReactNode;
  switch (status.kind) {
    case "checking":
      chip = (
        <span className={cn(chipBase, "border-border bg-card text-muted-foreground")}>
          <span
            aria-hidden="true"
            className="size-1.5 rounded-full bg-brand-accent motion-safe:animate-pulse"
          />
          Verificando citas…
        </span>
      );
      break;
    case "verified":
      chip = (
        <span
          className={cn(
            chipBase,
            "border-emerald-600/35 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200",
          )}
        >
          <ShieldCheckIcon className="size-3.5" aria-hidden="true" />
          Citas verificadas · {status.total}/{status.total}
        </span>
      );
      break;
    case "flagged":
      chip = (
        <button
          aria-controls={controlsId}
          className={cn(
            chipBase,
            "border-amber-600/45 bg-amber-500/12 text-amber-900 transition-colors hover:bg-amber-500/20 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-600 dark:text-amber-100",
          )}
          onClick={onReview}
          type="button"
        >
          <AlertTriangleIcon className="size-3.5" aria-hidden="true" />
          {status.flagged} de {status.total}{" "}
          {status.total === 1 ? "afirmación" : "afirmaciones"} por revisar
        </button>
      );
      break;
    case "partial":
      chip = (
        <span className={cn(chipBase, "border-border bg-card text-muted-foreground")}>
          <HelpCircleIcon className="size-3.5" aria-hidden="true" />
          Verificación parcial · {status.unchecked} sin verificar
        </span>
      );
      break;
    case "unavailable":
      chip = (
        <span className={cn(chipBase, "border-border bg-card text-muted-foreground")}>
          <HelpCircleIcon className="size-3.5" aria-hidden="true" />
          Citas sin verificación automática
        </span>
      );
      break;
    case "no-claims":
      chip = (
        <span className={cn(chipBase, "border-border bg-card text-muted-foreground")}>
          <HelpCircleIcon className="size-3.5" aria-hidden="true" />
          Sin afirmaciones verificables
        </span>
      );
      break;
    case "no-sources":
      chip = (
        <span
          className={cn(
            chipBase,
            "border-amber-600/45 bg-amber-500/12 text-amber-900 dark:text-amber-100",
          )}
        >
          <AlertTriangleIcon className="size-3.5" aria-hidden="true" />
          Sin fuentes oficiales
        </span>
      );
      break;
  }
  return <div role="status">{chip}</div>;
}

function AnswerProvenance({ metrics }: { metrics: TurnMetrics }) {
  const chips: { key: string; label: string; className: string; title: string }[] = [];
  if (metrics.answer_source === "medicine_card") {
    chips.push({
      key: "card",
      label: "Ficha verificada",
      title: "Respuesta tomada de una ficha estructurada revisada por un farmacéutico",
      className: "border-sky-600/35 bg-sky-500/10 text-sky-800 dark:text-sky-200",
    });
  }
  if (metrics.language === "quz") {
    chips.push({
      key: "quz",
      label: "Quechua Sureño",
      title: "Respuesta en Quechua Sureño con referencia clínica en español",
      className: "border-violet-600/35 bg-violet-500/10 text-violet-800 dark:text-violet-200",
    });
  }
  if (metrics.reading_level === "plain") {
    chips.push({
      key: "plain",
      label: "Lenguaje sencillo",
      title: "Explicación simplificada que conserva dosis y advertencias exactas",
      className: "border-teal-600/35 bg-teal-500/10 text-teal-800 dark:text-teal-200",
    });
  }
  if (metrics.cache_status === "exact_hit" || metrics.cache_status === "semantic_hit") {
    chips.push({
      key: "cache",
      label: metrics.cache_status === "exact_hit" ? "Caché exacta" : "Caché semántica",
      title: "Respuesta reutilizada de una consulta anterior equivalente",
      className: "border-border bg-card text-muted-foreground",
    });
  }
  if (!chips.length) return null;
  return (
    <ul aria-label="Origen de la respuesta" className="flex flex-wrap gap-1.5">
      {chips.map((chip) => (
        <li
          className={cn(
            "rounded-md border px-2 py-0.5 text-[11px] font-semibold",
            chip.className,
          )}
          key={chip.key}
          title={chip.title}
        >
          {chip.label}
        </li>
      ))}
    </ul>
  );
}

function SafetyTriageBanner({ safety }: { safety: SafetyTriage }) {
  const isUrgent = safety.level === "urgent";
  return (
    <div
      className={cn(
        "rounded-xl p-4 text-sm",
        isUrgent
          ? "border-2 border-rose-600/70 bg-rose-500/12 text-foreground dark:border-rose-400/70"
          : "border border-amber-500/40 bg-amber-500/10 text-foreground",
      )}
      role={isUrgent ? "alert" : "status"}
    >
      <div className="flex items-start gap-3">
        <AlertTriangleIcon
          className={cn(
            "mt-0.5 shrink-0",
            isUrgent
              ? "size-5 text-rose-700 dark:text-rose-300"
              : "size-4 text-amber-700 dark:text-amber-300",
          )}
          aria-hidden="true"
        />
        <div className="min-w-0 flex-1 space-y-2">
          <p className={cn("font-semibold", isUrgent ? "text-base leading-snug" : "")}>
            {safety.title}
          </p>
          <p className="text-sm leading-relaxed text-foreground/85">{safety.message}</p>
          {safety.emergency_contacts.length > 0 ? (
            <ul
              aria-label="Números de emergencia"
              className="flex flex-wrap gap-2 pt-1"
            >
              {safety.emergency_contacts.map((contact) => (
                <li key={contact.number}>
                  <a
                    aria-label={`Llamar a ${contact.label}: ${contact.number}`}
                    className={cn(
                      "inline-flex min-h-11 items-center gap-2 rounded-lg border px-3.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rose-600",
                      isUrgent
                        ? "border-rose-700 bg-rose-700 text-white hover:bg-rose-800 dark:border-rose-300 dark:bg-rose-300 dark:text-rose-950 dark:hover:bg-rose-200"
                        : "border-amber-600/50 bg-background text-foreground hover:bg-muted",
                    )}
                    href={`tel:${contact.number.replace(/[^\d+]/g, "")}`}
                  >
                    <PhoneIcon className="size-4" aria-hidden="true" />
                    <span>{contact.label}</span>
                    <strong className="font-mono text-base tabular-nums">
                      {contact.number}
                    </strong>
                  </a>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function TurnMetricsBar({ metrics }: { metrics: TurnMetrics }) {
  const [expanded, setExpanded] = useState(false);
  const summary = summarizeTurnMetrics(metrics);
  return (
    <div className="rounded-xl border border-border bg-card/70">
      <button
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-3 px-3.5 py-2 text-left text-xs transition-colors hover:bg-muted/60"
        onClick={() => setExpanded((prev) => !prev)}
        type="button"
      >
        <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-muted-foreground">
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

function CitationVerificationPanel({
  citations,
  expanded,
  id,
  messageId,
  onCitationClick,
  onExpandedChange,
  report,
}: {
  citations: Citation[];
  expanded: boolean;
  id: string;
  messageId: string;
  onCitationClick: (
    citation: Citation,
    citations: Citation[],
    messageId: string,
  ) => void;
  onExpandedChange: (expanded: boolean) => void;
  report: CitationVerificationReport;
}) {
  const [showAllClaims, setShowAllClaims] = useState(false);
  if (report.claims.length === 0) return null;

  const hasFlags = report.flagged_count > 0;
  const hasUnchecked = report.unchecked_count > 0;
  const citationByLabel = new Map(citations.map((c) => [c.label, c]));
  const precisionPct =
    report.attribution_precision != null
      ? `${Math.round(report.attribution_precision * 100)}%`
      : null;

  // Flagged claims first so the reader sees what needs checking.
  const orderedClaims = report.claims
    .map((claim, index) => ({ claim, index }))
    .sort(
      (a, b) =>
        Number(isFlaggedVerdict(b.claim.verdict)) -
          Number(isFlaggedVerdict(a.claim.verdict)) || a.index - b.index,
    );
  const flaggedClaimCount = orderedClaims.filter(({ claim }) =>
    isFlaggedVerdict(claim.verdict),
  ).length;
  const visibleClaims =
    showAllClaims || flaggedClaimCount === 0
      ? orderedClaims
      : orderedClaims.slice(0, flaggedClaimCount);

  return (
    <section
      aria-label="Verificación de citas por afirmación"
      className={cn(
        "scroll-mt-4 rounded-xl border bg-card/80",
        hasFlags ? "border-amber-500/40" : "border-border",
      )}
      id={id}
    >
      <button
        aria-controls={`${id}-claims`}
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-left text-xs transition-colors hover:bg-muted/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent"
        onClick={() => onExpandedChange(!expanded)}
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
        <div className="space-y-2.5 border-t border-border px-3.5 py-3" id={`${id}-claims`}>
          {visibleClaims.map(({ claim, index: idx }) => {
            const meta = VERDICT_META[claim.verdict];
            const suggestedCitation = claim.suggested_label
              ? citationByLabel.get(claim.suggested_label)
              : undefined;
            return (
              <div
                className={cn(
                  "space-y-1 rounded-lg border bg-background/70 p-2.5 text-xs",
                  isFlaggedVerdict(claim.verdict)
                    ? "border-amber-500/45"
                    : "border-border/70",
                )}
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
          {visibleClaims.length < orderedClaims.length ? (
            <button
              className="rounded-md px-1 py-0.5 text-xs font-medium text-foreground underline underline-offset-4 hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent"
              onClick={() => setShowAllClaims(true)}
              type="button"
            >
              Mostrar las {orderedClaims.length} afirmaciones
            </button>
          ) : null}
          <p className="font-mono text-[10px] text-muted-foreground">
            Verificado en {formatDurationMs(report.latency_ms)}
            {report.judge_model ? ` · ${report.judge_model}` : ""}
          </p>
        </div>
      ) : null}
    </section>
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
                aria-pressed={reason === key}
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
            aria-label="Nota opcional para el equipo de revisión"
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
