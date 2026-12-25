"use client";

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
  ThumbsDownIcon,
  Volume2Icon,
  XCircleIcon,
} from "lucide-react";
import { useState } from "react";

import { Message, MessageContent, MessageResponse } from "@/components/ai-elements/message";
import { Reasoning, ReasoningTrigger } from "@/components/ai-elements/reasoning";
import { Conversation, ConversationContent } from "@/components/ui/chatcn/conversation";
import { ScrollToBottom } from "@/components/ui/chatcn/scroll-to-bottom";
import { Sources, type Source } from "@/components/ui/chatcn/sources";
import { GroundedText, GroundingMeter } from "@/components/ui/grounding-meter";
import type { CitationFlag } from "@/components/workspace/citation-part";
import { ComparisonTableCard } from "@/components/workspace/comparison-table-card";
import { MarkdownCitationResponse } from "@/components/workspace/markdown-citation-response";
import type { ChatMessage } from "@/components/workspace/workspace-provider";
import { useAnswerPlayback } from "@/hooks/use-answer-playback";
import { findPriorQuestion } from "@/hooks/use-turn-evaluations";
import {
  getAssistantCitations,
  getAssistantComparison,
  getAssistantMetrics,
  getAssistantSafety,
  getAssistantText,
} from "@/lib/assistant-parts";
import {
  mapVerdictToSupport,
  splitDraftSentences,
  type GroundedSentence,
} from "@/lib/grounding-meter";
import { formatCostUsd, formatDurationMs, summarizeTurnMetrics } from "@/lib/turn-metrics";
import { cn } from "@/lib/utils";
import type {
  CitationClaimVerdict,
  CitationVerdictKind,
  CitationVerificationReport,
  CitationVerificationState,
} from "@/lib/validation/citation-verification";
import { FEEDBACK_REASON_LABELS, feedbackSubmitResponseSchema, type FeedbackReason } from "@/lib/validation/feedback";
import type { Citation, RetrievalStatus, SafetyTriage, TurnMetrics } from "@/lib/validation/rag-stream";
import type { TurnEvalState } from "@/lib/validation/ragas";
import { annotateFlaggedMarkers, findUncoveredText, getAnswerTrustStatus, isFlaggedVerdict, type AnswerTrustStatus } from "@/lib/verification-status";
import { getCitationDocumentType } from "@/lib/workspace-view-model";

type OnCitationClick = (citation: Citation, citations: Citation[], messageId: string) => void;

const STAGE_LABELS: Record<string, string> = { router: "Enrutador", rerank: "Reranking", triage: "Triaje" };
const CHIP_BASE = "inline-flex h-6 shrink-0 items-center gap-1 rounded-full border px-2 text-[11px] font-medium";
const ACTION_BTN =
  "chatcn-focus inline-flex h-8 items-center gap-1.5 rounded-chatcn-md px-2 text-xs font-medium text-chatcn-fg-muted transition-colors duration-150 hover:bg-chatcn-fill-hover hover:text-chatcn-fg";

const VERDICT_META: Record<CitationVerdictKind, { label: string }> = {
  supported: { label: "Respaldada" },
  contradicted: { label: "Contradice la cita" },
  insufficient_evidence: { label: "Sin soporte en la página citada" },
  missing_citation: { label: "Sin etiqueta de cita" },
  unknown_citation: { label: "Cita inexistente" },
  unchecked: { label: "Sin verificar" },
};

function getVoiceUnavailableReason(metrics: TurnMetrics | null, trust: AnswerTrustStatus): string | null {
  if (metrics?.language === "quz") return "La lectura por voz no está disponible en quechua.";
  if (trust.kind === "checking") return "Audio disponible al completar la verificación de citas.";
  if (trust.kind === "flagged" || trust.kind === "partial" || trust.kind === "unavailable") {
    return "La lectura por voz requiere verificación de citas sin alertas.";
  }
  return null;
}

function buildGroundedSentences(
  claims: readonly CitationClaimVerdict[],
  text: string,
  citations: Citation[],
  citationByLabel: Map<string, Citation>,
  messageId: string,
  onCitationClick: OnCitationClick,
): GroundedSentence[] {
  const chars = Array.from(text.trim());
  return claims.map((claim, idx) => {
    const prev = idx > 0 ? claims[idx - 1] : null;
    const between = prev ? chars.slice(prev.end, claim.start).join("") : "";
    const support = mapVerdictToSupport(claim.verdict) ?? "supported";
    const sources = claim.cited_labels.map((label) => {
      const target = citationByLabel.get(label);
      const shortLabel = label.replace(/^S/, "");
      const page = target ? target.location.pageLabel ?? target.location.page : undefined;
      return {
        id: `${idx}-${label}`,
        label: shortLabel,
        title: target ? `${target.source.filename} · p. ${page}` : `Cita ${label} no encontrada`,
        onClick: target ? () => onCitationClick(target, citations, messageId) : undefined,
      };
    });
    const suggestedTarget = claim.suggested_label ? citationByLabel.get(claim.suggested_label) : undefined;
    return {
      id: `${messageId}-claim-${claim.start}-${claim.end}-${idx}`,
      text: claim.claim,
      support,
      reason: claim.reason,
      verdictLabel: VERDICT_META[claim.verdict].label,
      paragraphBreak: idx > 0 && between.includes("\n"),
      sources,
      suggestedSource: suggestedTarget
        ? {
            id: `${idx}-suggested-${suggestedTarget.label}`,
            label: suggestedTarget.label.replace(/^S/, ""),
            title: `${suggestedTarget.source.filename} · p. ${suggestedTarget.location.pageLabel ?? suggestedTarget.location.page}`,
            onClick: () => onCitationClick(suggestedTarget, citations, messageId),
          }
        : undefined,
    };
  });
}

function buildSourceItems(citations: Citation[]): Source[] {
  return citations.map((c) => {
    const page = c.location.pageLabel ?? c.location.page;
    const total = c.location.totalPages ? ` de ${c.location.totalPages}` : "";
    return {
      id: c.id,
      url: c.source.url ?? `#source-${c.id}`,
      title: c.source.filename,
      tile: c.source.filename,
      domain: `${getCitationDocumentType(c.source.filename)} · Pág. ${page}${total}`,
      snippet: c.excerpt,
    };
  });
}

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
  onCitationClick: OnCitationClick;
  onRetry?: () => void;
  retrievalStatus: RetrievalStatus | null;
  turnEvaluations?: Record<string, TurnEvalState>;
  voiceEnabled: boolean;
}) {
  const playback = useAnswerPlayback();
  return (
    <Conversation className="h-full min-h-0 flex-1">
      <ConversationContent
        className="max-w-3xl gap-6 px-4 pt-5 pb-6 md:px-6"
        label="Conversación"
      >
        {messages.map((message, idx) => (
          <Message
            className={cn("max-w-full", message.role === "user" && "ml-auto items-end")}
            data-role={message.role}
            data-slot="message"
            from={message.role}
            key={message.id}
          >
            <MessageContent
              className={cn(
                message.role === "user"
                  ? "group-[.is-user]:max-w-[85%] group-[.is-user]:rounded-2xl group-[.is-user]:bg-secondary group-[.is-user]:px-4 group-[.is-user]:py-2.5 group-[.is-user]:text-sm group-[.is-user]:leading-6 group-[.is-user]:text-foreground"
                  : "group-[.is-assistant]:w-full group-[.is-assistant]:text-[0.95rem] group-[.is-assistant]:leading-7",
              )}
            >
              {message.role === "assistant" && idx === messages.length - 1 && retrievalStatus && getAssistantSafety(message.parts)?.level !== "urgent" ? (
                <Reasoning className="mb-1" defaultOpen={retrievalStatus.state === "active"} isStreaming={retrievalStatus.state === "active"}>
                  <ReasoningTrigger className="text-xs" getThinkingMessage={() => retrievalStatus.label} />
                </Reasoning>
              ) : null}
              {message.role === "assistant" ? (
                <AssistantParts
                  active={activeMessageId === message.id}
                  activeCitationId={activeCitationId}
                  citationVerification={citationVerifications?.[message.id]}
                  evaluation={turnEvaluations?.[message.id]}
                  isRetrieving={retrievalStatus?.state === "active"}
                  message={message}
                  onCitationClick={onCitationClick}
                  playback={playback}
                  question={findPriorQuestion(messages, idx)}
                  voiceEnabled={voiceEnabled && !(idx === messages.length - 1 && (isLoading || error))}
                />
              ) : (
                message.parts.map((part, pIdx) => (part.type === "text" ? <MessageResponse key={`${message.id}-text-${pIdx}`}>{part.text}</MessageResponse> : null))
              )}
            </MessageContent>
          </Message>
        ))}
        {error ? (
          <div className="flex items-center justify-between gap-4 rounded-xl bg-destructive/8 px-3.5 py-2.5 text-xs text-destructive ring-1 ring-destructive/15" role="alert">
            <span>{error}</span>
            {onRetry ? <button className="shrink-0 rounded-md px-2 py-1 font-medium underline underline-offset-4 hover:bg-destructive/10" onClick={onRetry} type="button">Reintentar</button> : null}
          </div>
        ) : null}
        {retrievalStatus && messages.at(-1)?.role !== "assistant" ? (
          <Message data-role="assistant" data-slot="message" from="assistant" key="retrieval-status">
            <MessageContent>
              <Reasoning className="mb-1" defaultOpen={retrievalStatus.state === "active"} isStreaming={retrievalStatus.state === "active"}>
                <ReasoningTrigger className="text-xs" getThinkingMessage={() => retrievalStatus.label} />
              </Reasoning>
            </MessageContent>
          </Message>
        ) : null}
      </ConversationContent>
      <ScrollToBottom when="away" />
    </Conversation>
  );
}

function buildCitationFlags(report: CitationVerificationReport | null): Map<number, CitationFlag> {
  const citationFlags = new Map<number, CitationFlag>();
  report?.claims.forEach((claim, i) => {
    if (isFlaggedVerdict(claim.verdict)) {
      citationFlags.set(i, { label: VERDICT_META[claim.verdict].label, reason: claim.reason });
    }
  });
  return citationFlags;
}

function scrollElementIntoView(targetEl: HTMLElement | null) {
  if (!targetEl) return;
  targetEl.scrollIntoView({
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    block: "nearest",
  });
}

function deriveAssistantView(
  message: ChatMessage,
  isRetrieving: boolean,
  citationVerification: CitationVerificationState | undefined,
  voiceEnabled: boolean,
  onCitationClick: OnCitationClick,
) {
  const citations = getAssistantCitations(message.parts);
  const comparison = getAssistantComparison(message.parts);
  const metrics = getAssistantMetrics(message.parts);
  const safety = getAssistantSafety(message.parts);
  const text = getAssistantText(message.parts);
  const isStreaming = message.parts.some((p) => p.type === "text" && p.state === "streaming");
  const isPending = isRetrieving || isStreaming;
  const isUrgent = safety?.level === "urgent";
  const report = !isStreaming && citationVerification?.status === "ready" ? citationVerification.data : null;
  const citationByLabel = new Map(citations.map((c) => [c.label, c]));
  // Unchecked claims stay in the answer but out of the meter, which scores verified sentences only.
  const checkedClaims = report?.claims.filter((c) => c.verdict !== "unchecked") ?? [];
  const uncovered = findUncoveredText(text, report?.claims ?? []);
  const trust = getAnswerTrustStatus(citations.length, citationVerification, report ? uncovered.citedCount : 0);
  const coversWholeAnswer = report !== null && checkedClaims.length === report.claims.length && uncovered.segments.length === 0;
  const groundedSentences = buildGroundedSentences(checkedClaims, text, citations, citationByLabel, message.id, onCitationClick);

  return {
    checkedClaims,
    citationFlags: buildCitationFlags(report),
    citations,
    comparison,
    displayText: report ? annotateFlaggedMarkers(text, report.claims, new Set(citations.map((c) => c.label))) : text,
    draftSentences: !isStreaming && citationVerification?.status === "loading" && citations.length > 0 ? splitDraftSentences(text) : [],
    groundedSentences,
    isPending,
    isStreaming,
    isUrgent,
    metrics,
    metricsSummary: metrics ? summarizeTurnMetrics(metrics) : null,
    report,
    safety,
    showHeaderChips: !isPending && !isUrgent && !(citations.length === 0 && metrics?.answer_source === "medicine_card"),
    sourceItems: buildSourceItems(citations),
    text,
    trust,
    unverifiedCount: report ? report.claims.length - checkedClaims.length + uncovered.citedCount : 0,
    // The sentence view prints claims only, so anything outside them would vanish from the answer.
    useGroundedText: groundedSentences.length > 0 && coversWholeAnswer && !/(^|\n)\s*(#{1,6}\s|\||```)/.test(text) && !comparison,
    voiceCanPlay: Boolean(voiceEnabled && text.trim() && !getVoiceUnavailableReason(metrics, trust)),
  };
}

function MetricsToggleButton({
  expanded,
  metrics,
  metricsSummary,
  onToggle,
}: {
  expanded: boolean;
  metrics: TurnMetrics;
  metricsSummary: ReturnType<typeof summarizeTurnMetrics>;
  onToggle: () => void;
}) {
  return (
    <button
      aria-expanded={expanded}
      className="chatcn-focus ml-auto inline-flex h-7 items-center gap-1.5 rounded-chatcn-md px-2 text-[11px] text-chatcn-fg-subtle transition-colors hover:bg-chatcn-fill-hover hover:text-chatcn-fg"
      onClick={onToggle}
      type="button"
    >
      <ClockIcon className="size-3" aria-hidden="true" />
      <span className="font-mono tabular-nums">{formatDurationMs(metricsSummary.firstTokenMs)}</span>
      <span aria-hidden="true" className="text-border">·</span>
      <span className="font-mono tabular-nums">{formatDurationMs(metricsSummary.totalMs)}</span>
      <span aria-hidden="true" className="text-border">·</span>
      <span className="inline-flex items-center gap-0.5 font-mono tabular-nums">
        <CoinsIcon className="size-3" aria-hidden="true" />
        {formatCostUsd(metrics.estimated_cost_usd)}
      </span>
      {expanded ? <ChevronDownIcon className="size-3" aria-hidden="true" /> : <ChevronRightIcon className="size-3" aria-hidden="true" />}
    </button>
  );
}

function AssistantVoiceButton({
  isUrgent,
  messageId,
  playback,
  safety,
  text,
}: {
  isUrgent: boolean;
  messageId: string;
  playback: ReturnType<typeof useAnswerPlayback>;
  safety: SafetyTriage | null;
  text: string;
}) {
  const playing = playback.playingId === messageId;
  const label = playing ? (playback.loading ? "Preparando…" : "Detener") : "Escuchar";

  return (
    <button
      aria-pressed={playing}
      className={cn(ACTION_BTN, playing && "bg-chatcn-fill-active text-chatcn-fg")}
      onClick={() => {
        if (playing) playback.stop();
        else void playback.play(messageId, safety?.level === "caution" ? `${safety.message} ${text}` : text, isUrgent);
      }}
      type="button"
    >
      {playing ? <SquareIcon className="size-3.5" aria-hidden="true" /> : <Volume2Icon className="size-3.5" aria-hidden="true" />}
      <span>{label}</span>
    </button>
  );
}

function AssistantFeedbackSection({
  answer,
  canReport,
  citations,
  feedbackOpen,
  feedbackSubmitted,
  onClose,
  onSubmitted,
  question,
  turnId,
}: {
  answer: string;
  canReport: boolean;
  citations: Citation[];
  feedbackOpen: boolean;
  feedbackSubmitted: { draftId: number; merged: boolean } | null;
  onClose: () => void;
  onSubmitted: (res: { draftId: number; merged: boolean }) => void;
  question: string;
  turnId: string;
}) {
  if (feedbackSubmitted) {
    return (
      <div className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-xs text-foreground">
        <CheckCircle2Icon className="size-3.5 text-emerald-700 dark:text-emerald-400" aria-hidden="true" />
        <span>Reporte enviado a /evals · Borrador #{feedbackSubmitted.draftId}{feedbackSubmitted.merged ? " (fusionado)" : ""}</span>
      </div>
    );
  }
  if (!feedbackOpen || !canReport) return null;
  return <TurnFeedbackForm answer={answer} citations={citations} onClose={onClose} onSubmitted={onSubmitted} question={question} turnId={turnId} />;
}

function AssistantActionRow({
  activeCitationId,
  canReport,
  citations,
  feedbackOpen,
  feedbackSubmitted,
  isUrgent,
  messageId,
  metrics,
  metricsOpen,
  metricsSummary,
  onCitationClick,
  onToggleFeedback,
  onToggleMetrics,
  onToggleSources,
  playback,
  safety,
  sourceItems,
  sourcesOpen,
  text,
  voiceCanPlay,
}: {
  activeCitationId: string | null;
  canReport: boolean;
  citations: Citation[];
  feedbackOpen: boolean;
  feedbackSubmitted: boolean;
  isUrgent: boolean;
  messageId: string;
  metrics: TurnMetrics | null;
  metricsOpen: boolean;
  metricsSummary: ReturnType<typeof summarizeTurnMetrics> | null;
  onCitationClick: OnCitationClick;
  onToggleFeedback: () => void;
  onToggleMetrics: () => void;
  onToggleSources: (open: boolean) => void;
  playback: ReturnType<typeof useAnswerPlayback>;
  safety: SafetyTriage | null;
  sourceItems: Source[];
  sourcesOpen: boolean;
  text: string;
  voiceCanPlay: boolean;
}) {
  const sourcesLabel = `${citations.length} ${citations.length === 1 ? "fuente" : "fuentes"}`;

  return (
    <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
      {sourceItems.length > 0 && (
        <Sources
          activeId={activeCitationId}
          className="contents"
          label={sourcesLabel}
          onOpenChange={onToggleSources}
          onSelect={(_, idx) => { const cit = citations[idx]; if (cit) onCitationClick(cit, citations, messageId); }}
          open={sourcesOpen}
          panelClassName="order-last w-full basis-full"
          sources={sourceItems}
        />
      )}
      {voiceCanPlay && <AssistantVoiceButton isUrgent={isUrgent} messageId={messageId} playback={playback} safety={safety} text={text} />}
      {canReport && !feedbackSubmitted && (
        <button aria-expanded={feedbackOpen} className={cn(ACTION_BTN, feedbackOpen && "bg-chatcn-fill-active text-chatcn-fg")} onClick={onToggleFeedback} type="button">
          <ThumbsDownIcon className="size-3.5" aria-hidden="true" />
          <span>Reportar</span>
        </button>
      )}
      {metrics && metricsSummary && (
        <MetricsToggleButton expanded={metricsOpen} metrics={metrics} metricsSummary={metricsSummary} onToggle={onToggleMetrics} />
      )}
    </div>
  );
}

function AssistantFooterBar({
  activeCitationId,
  citations,
  isPending,
  isUrgent,
  messageId,
  metrics,
  metricsSummary,
  onCitationClick,
  playback,
  question,
  safety,
  sourceItems,
  text,
  voiceCanPlay,
}: {
  activeCitationId: string | null;
  citations: Citation[];
  isPending: boolean;
  isUrgent: boolean;
  messageId: string;
  metrics: TurnMetrics | null;
  metricsSummary: ReturnType<typeof summarizeTurnMetrics> | null;
  onCitationClick: OnCitationClick;
  playback: ReturnType<typeof useAnswerPlayback>;
  question: string;
  safety: SafetyTriage | null;
  sourceItems: Source[];
  text: string;
  voiceCanPlay: boolean;
}) {
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [metricsOpen, setMetricsOpen] = useState(false);
  const [feedbackSubmitted, setFeedbackSubmitted] = useState<{ draftId: number; merged: boolean } | null>(null);

  const canReport = !isPending && Boolean(text) && Boolean(question);
  const hasActions = sourceItems.length > 0 || voiceCanPlay || canReport || Boolean(metricsSummary);
  if (!hasActions) return null;

  return (
    <div className="space-y-2 pt-0.5">
      <AssistantActionRow
        activeCitationId={activeCitationId}
        canReport={canReport}
        citations={citations}
        feedbackOpen={feedbackOpen}
        feedbackSubmitted={feedbackSubmitted !== null}
        isUrgent={isUrgent}
        messageId={messageId}
        metrics={metrics}
        metricsOpen={metricsOpen}
        metricsSummary={metricsSummary}
        onCitationClick={onCitationClick}
        onToggleFeedback={() => setFeedbackOpen((v) => !v)}
        onToggleMetrics={() => setMetricsOpen((v) => !v)}
        onToggleSources={setSourcesOpen}
        playback={playback}
        safety={safety}
        sourceItems={sourceItems}
        sourcesOpen={sourcesOpen}
        text={text}
        voiceCanPlay={voiceCanPlay}
      />

      {playback.error?.id === messageId && <p className="text-xs text-destructive" role="alert">{playback.error.message}</p>}
      <AssistantFeedbackSection
        answer={text}
        canReport={canReport}
        citations={citations}
        feedbackOpen={feedbackOpen}
        feedbackSubmitted={feedbackSubmitted}
        onClose={() => setFeedbackOpen(false)}
        onSubmitted={(res) => { setFeedbackSubmitted(res); setFeedbackOpen(false); }}
        question={question}
        turnId={messageId}
      />
      {metricsOpen && metrics && metricsSummary && <TurnMetricsDetails metrics={metrics} summary={metricsSummary} />}
    </div>
  );
}

function AssistantGroundingSection({
  activeSentence,
  onActiveChange,
  onPinnedChange,
  onSelectSentence,
  pinnedSentence,
  verificationPanelId,
  view,
}: {
  activeSentence: number | null;
  onActiveChange: (index: number | null) => void;
  onPinnedChange: (index: number | null) => void;
  onSelectSentence: (index: number) => void;
  pinnedSentence: number | null;
  verificationPanelId: string;
  view: ReturnType<typeof deriveAssistantView>;
}) {
  if (view.groundedSentences.length > 0) {
    return (
      <GroundingMeter
        active={activeSentence}
        id={verificationPanelId}
        meta={view.report ? `${view.unverifiedCount > 0 ? `${view.unverifiedCount} sin verificar · ` : ""}${formatDurationMs(view.report.latency_ms)}` : undefined}
        onActiveChange={onActiveChange}
        onPinnedChange={onPinnedChange}
        onSelect={view.useGroundedText ? onSelectSentence : undefined}
        pinned={pinnedSentence}
        sentences={view.groundedSentences}
      />
    );
  }
  if (view.draftSentences.length > 0) {
    return <GroundingMeter checked={0} id={verificationPanelId} sentences={view.draftSentences} />;
  }
  return null;
}

function AssistantAnswerBody({
  active,
  activeCitationId,
  activeSentence,
  messageId,
  onActiveChange,
  onCitationClick,
  sentenceIdPrefix,
  view,
}: {
  active: boolean;
  activeCitationId: string | null;
  activeSentence: number | null;
  messageId: string;
  onActiveChange: (index: number | null) => void;
  onCitationClick: OnCitationClick;
  sentenceIdPrefix: string;
  view: ReturnType<typeof deriveAssistantView>;
}) {
  if (view.useGroundedText) {
    return (
      <GroundedText
        active={activeSentence}
        className="text-[0.95rem] leading-7 text-foreground"
        onActiveChange={onActiveChange}
        sentenceIdPrefix={sentenceIdPrefix}
        sentences={view.groundedSentences}
      />
    );
  }
  return (
    <MarkdownCitationResponse
      active={active}
      activeCitationId={activeCitationId}
      citationFlags={view.citationFlags}
      citations={view.citations}
      className="text-[0.95rem] leading-7 text-foreground [&_p]:my-0"
      isStreaming={view.isStreaming}
      messageId={messageId}
      onCitationClick={onCitationClick}
      text={view.displayText}
    />
  );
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
  onCitationClick: OnCitationClick;
  question: string;
  playback: ReturnType<typeof useAnswerPlayback>;
  voiceEnabled: boolean;
}) {
  const [activeSentence, setActiveSentence] = useState<number | null>(null);
  const [pinnedSentence, setPinnedSentence] = useState<number | null>(null);
  const view = deriveAssistantView(message, isRetrieving, citationVerification, voiceEnabled, onCitationClick);
  const sentenceIdPrefix = `grounded-${message.id}`;
  const verificationPanelId = `verification-${message.id}`;

  function scrollToSentence(index: number) {
    setActiveSentence(index);
    scrollElementIntoView(document.getElementById(`${sentenceIdPrefix}-${index}`));
  }

  function reviewFlaggedClaims() {
    const firstFlaggedIdx = view.checkedClaims.findIndex((c) => isFlaggedVerdict(c.verdict));
    if (firstFlaggedIdx >= 0) {
      setPinnedSentence(firstFlaggedIdx);
      setActiveSentence(firstFlaggedIdx);
    }
    window.requestAnimationFrame(() => {
      const el = firstFlaggedIdx >= 0 ? document.getElementById(`${sentenceIdPrefix}-${firstFlaggedIdx}`) : null;
      scrollElementIntoView(el ?? document.getElementById(verificationPanelId));
    });
  }

  return (
    <div className="space-y-3">
      {view.isUrgent && view.safety && <SafetyTriageBanner safety={view.safety} />}
      {view.showHeaderChips && (
        <div className="flex flex-wrap items-center gap-1.5">
          <AnswerTrustChip controlsId={verificationPanelId} onReview={reviewFlaggedClaims} status={view.trust} />
          {view.metrics && <AnswerProvenance metrics={view.metrics} />}
        </div>
      )}
      {view.safety && !view.isUrgent && <SafetyTriageBanner safety={view.safety} />}

      <AssistantAnswerBody
        active={active}
        activeCitationId={activeCitationId}
        activeSentence={activeSentence ?? pinnedSentence}
        messageId={message.id}
        onActiveChange={setActiveSentence}
        onCitationClick={onCitationClick}
        sentenceIdPrefix={sentenceIdPrefix}
        view={view}
      />

      {view.comparison && (
        <ComparisonTableCard active={active} activeCitationId={activeCitationId} citations={view.citations} comparison={view.comparison} messageId={message.id} onCitationClick={onCitationClick} />
      )}

      <AssistantGroundingSection
        activeSentence={activeSentence}
        onActiveChange={setActiveSentence}
        onPinnedChange={setPinnedSentence}
        onSelectSentence={scrollToSentence}
        pinnedSentence={pinnedSentence}
        verificationPanelId={verificationPanelId}
        view={view}
      />

      {!view.isStreaming && (
        <AssistantFooterBar activeCitationId={activeCitationId} citations={view.citations} isPending={view.isPending} isUrgent={view.isUrgent} messageId={message.id} metrics={view.metrics} metricsSummary={view.metricsSummary} onCitationClick={onCitationClick} playback={playback} question={question} safety={view.safety} sourceItems={view.sourceItems} text={view.text} voiceCanPlay={view.voiceCanPlay} />
      )}

      {evaluation && <TurnEvaluationBadge evaluation={evaluation} />}
    </div>
  );
}

function AnswerTrustChip({ controlsId, onReview, status }: { controlsId: string; onReview: () => void; status: AnswerTrustStatus }) {
  if (status.kind === "flagged") {
    return (
      <div role="status">
        <button
          aria-controls={controlsId}
          className={cn(
            CHIP_BASE,
            "border-chatcn-amber-border bg-chatcn-amber-bg text-chatcn-amber transition-colors hover:brightness-95 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent",
          )}
          onClick={onReview}
          type="button"
        >
          <AlertTriangleIcon className="size-3" aria-hidden="true" />
          {status.flagged} de {status.total} por revisar
        </button>
      </div>
    );
  }
  const styleMap: Record<Exclude<AnswerTrustStatus["kind"], "flagged">, { cls: string; icon: React.ReactNode; label: string }> = {
    checking: { cls: "border-border bg-card text-muted-foreground", icon: <span aria-hidden="true" className="size-1.5 rounded-full bg-brand-accent motion-safe:animate-pulse" />, label: "Verificando citas…" },
    verified: { cls: "border-chatcn-green-border bg-chatcn-green-bg text-chatcn-green", icon: <ShieldCheckIcon className="size-3" aria-hidden="true" />, label: `Verificado · ${status.kind === "verified" ? `${status.total}/${status.total}` : ""}` },
    partial: { cls: "border-border bg-card text-muted-foreground", icon: <HelpCircleIcon className="size-3" aria-hidden="true" />, label: `Verificación parcial · ${status.kind === "partial" ? status.unchecked : 0} sin verificar` },
    unavailable: { cls: "border-border bg-card text-muted-foreground", icon: <HelpCircleIcon className="size-3" aria-hidden="true" />, label: "Sin verificación automática" },
    "no-claims": { cls: "border-border bg-card text-muted-foreground", icon: <HelpCircleIcon className="size-3" aria-hidden="true" />, label: "Sin afirmaciones verificables" },
    "no-sources": { cls: "border-chatcn-amber-border bg-chatcn-amber-bg text-chatcn-amber", icon: <AlertTriangleIcon className="size-3" aria-hidden="true" />, label: "Sin fuentes oficiales" },
  };
  const item = styleMap[status.kind];
  return <div role="status"><span className={cn(CHIP_BASE, item.cls)}>{item.icon}{item.label}</span></div>;
}

function AnswerProvenance({ metrics }: { metrics: TurnMetrics }) {
  const chips = [
    metrics.answer_source === "medicine_card" && { key: "card", label: "Ficha verificada", title: "Respuesta tomada de una ficha estructurada revisada por un farmacéutico", cls: "border-chatcn-blue-border bg-chatcn-blue-bg text-chatcn-blue" },
    metrics.language === "quz" && { key: "quz", label: "Quechua Sureño", title: "Respuesta en Quechua Sureño con referencia clínica en español", cls: "border-chatcn-purple-border bg-chatcn-purple-bg text-chatcn-purple" },
    metrics.reading_level === "plain" && { key: "plain", label: "Lenguaje sencillo", title: "Explicación simplificada que conserva dosis y advertencias exactas", cls: "border-chatcn-teal-border bg-chatcn-teal-bg text-chatcn-teal" },
    (metrics.cache_status === "exact_hit" || metrics.cache_status === "semantic_hit") && { key: "cache", label: metrics.cache_status === "exact_hit" ? "Caché exacta" : "Caché semántica", title: "Respuesta reutilizada de una consulta anterior equivalente", cls: "border-border bg-card text-muted-foreground" },
  ].filter((c): c is { key: string; label: string; title: string; cls: string } => Boolean(c));
  if (!chips.length) return null;
  return (
    <ul aria-label="Origen de la respuesta" className="flex flex-wrap gap-1.5">
      {chips.map((c) => <li className={cn("inline-flex h-6 items-center rounded-full border px-2 text-[11px] font-medium", c.cls)} key={c.key} title={c.title}>{c.label}</li>)}
    </ul>
  );
}

function SafetyTriageBanner({ safety }: { safety: SafetyTriage }) {
  const isUrgent = safety.level === "urgent";
  return (
    <div className={cn("rounded-xl p-3.5 text-sm", isUrgent ? "border-2 border-rose-600/70 bg-rose-500/12 text-foreground dark:border-rose-400/70" : "border border-amber-500/40 bg-amber-500/10 text-foreground")} role={isUrgent ? "alert" : "status"}>
      <div className="flex items-start gap-3">
        <AlertTriangleIcon className={cn("mt-0.5 shrink-0", isUrgent ? "size-5 text-rose-700 dark:text-rose-300" : "size-4 text-amber-700 dark:text-amber-300")} aria-hidden="true" />
        <div className="min-w-0 flex-1 space-y-1.5">
          <p className={cn("font-semibold", isUrgent && "text-base leading-snug")}>{safety.title}</p>
          <p className="text-sm leading-relaxed text-foreground/85">{safety.message}</p>
          {safety.emergency_contacts.length > 0 ? (
            <ul aria-label="Números de emergencia" className="flex flex-wrap gap-2 pt-1">
              {safety.emergency_contacts.map((c) => (
                <li key={c.number}>
                  <a aria-label={`Llamar a ${c.label}: ${c.number}`} className={cn("inline-flex min-h-11 items-center gap-2 rounded-lg border px-3.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rose-600", isUrgent ? "border-rose-700 bg-rose-700 text-white hover:bg-rose-800 dark:border-rose-300 dark:bg-rose-300 dark:text-rose-950 dark:hover:bg-rose-200" : "border-amber-600/50 bg-background text-foreground hover:bg-muted")} href={`tel:${c.number.replace(/[^\d+]/g, "")}`}>
                    <PhoneIcon className="size-4" aria-hidden="true" />
                    <span>{c.label}</span>
                    <strong className="font-mono text-base tabular-nums">{c.number}</strong>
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

function TurnMetricsDetails({
  metrics,
  summary,
}: {
  metrics: TurnMetrics;
  summary: ReturnType<typeof summarizeTurnMetrics>;
}) {
  return (
    <div className="grid grid-cols-1 gap-4 rounded-xl border border-border bg-card/70 px-3.5 py-3 text-xs sm:grid-cols-2">
      <div className="space-y-1.5">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground">Latencia por etapa</p>
        <dl className="space-y-1">
          {summary.stageRows.map((row) => <div className="flex items-center justify-between gap-2" key={row.key}><dt className="text-muted-foreground">{row.label}</dt><dd className="font-mono font-medium text-foreground">{formatDurationMs(row.ms)}</dd></div>)}
          {summary.firstTokenMs != null ? <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-1"><dt className="text-muted-foreground">Primer token (TTFT)</dt><dd className="font-mono font-medium text-foreground">{formatDurationMs(summary.firstTokenMs)}</dd></div> : null}
        </dl>
        {metrics.rewritten_query ? <div className="mt-2 rounded-lg border border-border/70 bg-muted/40 px-2.5 py-1.5 text-[11px] text-muted-foreground"><span className="font-semibold text-foreground">Consulta ES usada:</span> {metrics.rewritten_query}</div> : null}
      </div>
      <div className="space-y-1.5">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground">Tokens y costo estimado</p>
        {metrics.usage.length > 0 ? (
          <ul className="space-y-1.5">
            {metrics.usage.map((item) => (
              <li className="flex items-center justify-between gap-2" key={`${item.stage}-${item.model}-${item.input_tokens ?? "n"}-${item.output_tokens ?? "n"}-${item.requests ?? "n"}`}>
                <span className="min-w-0 truncate text-muted-foreground"><span className="font-medium text-foreground">{STAGE_LABELS[item.stage] ?? "Respuesta"}</span> <span className="font-mono text-[10px]">({item.model})</span></span>
                <span className="shrink-0 font-mono text-[11px] text-foreground">{item.requests != null ? `${item.requests} ${item.requests === 1 ? "consulta" : "consultas"}` : `${item.input_tokens ?? "—"} in / ${item.output_tokens ?? "—"} out`}</span>
              </li>
            ))}
          </ul>
        ) : <p className="text-muted-foreground">Sin llamadas a modelos registradas.</p>}
        <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-1">
          <span className="text-muted-foreground">Costo estimado{metrics.pricing_date ? ` (${metrics.pricing_date})` : ""}</span>
          <span className="font-mono font-semibold text-foreground">{formatCostUsd(metrics.estimated_cost_usd)}</span>
        </div>
      </div>
    </div>
  );
}

function TurnEvaluationBadge({ evaluation }: { evaluation: TurnEvalState }) {
  const [expanded, setExpanded] = useState(false);
  if (evaluation.status !== "ready") {
    return (
      <div className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-2.5 py-1 text-xs text-muted-foreground">
        {evaluation.status === "loading" ? <><span className="size-1.5 animate-pulse rounded-full bg-brand-accent" />Evaluando fidelidad con RAGAS…</> : evaluation.message}
      </div>
    );
  }
  const { faithfulness, response_relevancy: relevancy, claims, judge_model: judgeModel } = evaluation.data;
  const pct = (v: number | null | undefined) => (v != null ? `${Math.round(v * 100)}%` : "—");
  return (
    <div className="rounded-xl border border-border bg-card/80">
      <button aria-expanded={expanded} className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-xs transition-colors hover:bg-muted/60" onClick={() => setExpanded((p) => !p)} type="button">
        <span className="flex flex-wrap items-center gap-2 font-medium text-foreground">
          <span className="rounded bg-foreground px-1.5 py-0.5 font-mono text-[10px] font-semibold text-background">RAGAS</span>
          <span>Fidelidad <strong>{pct(faithfulness)}</strong></span>
          <span aria-hidden="true" className="text-border">·</span>
          <span>Relevancia <strong>{pct(relevancy)}</strong></span>
          {claims.length > 0 ? <><span aria-hidden="true" className="text-border">·</span><span className="text-muted-foreground">{claims.filter((c) => c.supported).length}/{claims.length} afirmaciones</span></> : null}
        </span>
        {claims.length > 0 ? (expanded ? <ChevronDownIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" /> : <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />) : null}
      </button>
      {expanded && claims.length > 0 ? (
        <div className="space-y-1.5 border-t border-border px-3 py-2.5">
          {claims.map((c) => (
            <div className="flex items-start gap-2 text-xs" key={`${c.supported ? "ok" : "no"}-${c.claim}`}>
              {c.supported ? <CheckCircle2Icon className="mt-0.5 size-3.5 shrink-0 text-emerald-700 dark:text-emerald-400" aria-hidden="true" /> : <XCircleIcon className="mt-0.5 size-3.5 shrink-0 text-rose-700 dark:text-rose-400" aria-hidden="true" />}
              <div className="min-w-0"><p className="font-medium text-foreground">{c.claim}</p><p className="text-[11px] text-muted-foreground">{c.reason}</p></div>
            </div>
          ))}
          {judgeModel ? <p className="pt-1 font-mono text-[10px] text-muted-foreground">Juez: {judgeModel}</p> : null}
        </div>
      ) : null}
    </div>
  );
}

function TurnFeedbackForm({
  answer,
  citations,
  onClose,
  onSubmitted,
  question,
  turnId,
}: {
  answer: string;
  citations: Citation[];
  onClose: () => void;
  onSubmitted: (res: { draftId: number; merged: boolean }) => void;
  question: string;
  turnId: string;
}) {
  const [reason, setReason] = useState<FeedbackReason>("wrong_source");
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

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
          observed_citations: citations.map((c) => ({ label: c.label, chunk_id: c.source.chunkId, document_id: c.source.documentId, document_version: c.source.documentVersion, filename: c.source.filename, page: c.location.page })),
          user_comment: comment.trim(),
        }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const parsed = feedbackSubmitResponseSchema.parse(await response.json());
      onSubmitted({ draftId: parsed.draft.id, merged: parsed.merged_duplicate });
    } catch {
      setSubmitError("No se pudo registrar el reporte. Inténtalo nuevamente.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-2.5 rounded-xl border border-border bg-card p-3 text-xs">
      <p className="font-medium text-foreground">¿Qué falló en esta respuesta? Se enviará a la cola de revisión en /evals.</p>
      <div className="flex flex-wrap gap-1.5">
        {(Object.keys(FEEDBACK_REASON_LABELS) as FeedbackReason[]).map((key) => (
          <button aria-pressed={reason === key} className={cn("rounded-lg border px-2.5 py-1 text-[11px] font-medium transition-colors", reason === key ? "border-foreground bg-foreground text-background" : "border-border bg-background text-foreground hover:bg-muted")} key={key} onClick={() => setReason(key)} type="button">
            {FEEDBACK_REASON_LABELS[key]}
          </button>
        ))}
      </div>
      <textarea aria-label="Nota opcional para el equipo de revisión" className="min-h-14 w-full rounded-lg border border-input bg-background p-2 text-xs text-foreground" onChange={(e) => setComment(e.target.value)} placeholder="Nota opcional (no incluyas DNI, teléfono ni datos personales)…" value={comment} />
      {submitError ? <p className="text-destructive" role="alert">{submitError}</p> : null}
      <div className="flex items-center gap-2">
        <button className="rounded-lg bg-foreground px-3 py-1.5 font-medium text-background disabled:opacity-50" disabled={submitting} onClick={() => void handleSubmit()} type="button">{submitting ? "Enviando…" : "Enviar a revisión"}</button>
        <button className="rounded-lg border border-border px-3 py-1.5 text-muted-foreground hover:bg-muted" onClick={onClose} type="button">Cancelar</button>
      </div>
    </div>
  );
}
