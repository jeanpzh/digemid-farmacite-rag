"use client";

import { XIcon } from "lucide-react";
import * as React from "react";

import {
  computeGroundingSummary,
  segmentWeight,
  type GroundedSentence,
  type GroundingSummary,
  type GroundingSupport,
} from "@/lib/grounding-meter";
import { cn } from "@/lib/utils";

export interface GroundingMeterLabels {
  grounded: string;
  checking: string;
  supported: string;
  supportedPlural: string;
  partial: string;
  partialPlural: string;
  unsupported: string;
  unsupportedPlural: string;
  noSource: string;
  unchecked: string;
  meterLabel: string;
  sentencePosition: (index: number, total: number, supportLabel: string) => string;
}

const DEFAULT_LABELS: GroundingMeterLabels = {
  grounded: "respaldado",
  checking: "Verificando respaldo…",
  supported: "respaldada",
  supportedPlural: "respaldadas",
  partial: "parcial",
  partialPlural: "parciales",
  unsupported: "sin respaldo",
  unsupportedPlural: "sin respaldo",
  noSource: "Sin fuente",
  unchecked: "sin verificar",
  meterLabel: "Medidor de respaldo por oración",
  sentencePosition: (index, total, supportLabel) =>
    `Oración ${index} de ${total}: ${supportLabel}`,
};

function mergeLabels(overrides?: Partial<GroundingMeterLabels>): GroundingMeterLabels {
  return overrides ? { ...DEFAULT_LABELS, ...overrides } : DEFAULT_LABELS;
}

function supportWord(
  support: GroundingSupport,
  count: number,
  labels: GroundingMeterLabels,
): string {
  if (support === "supported") return count === 1 ? labels.supported : labels.supportedPlural;
  if (support === "partial") return count === 1 ? labels.partial : labels.partialPlural;
  return count === 1 ? labels.unsupported : labels.unsupportedPlural;
}

function sentenceKey(sentence: GroundedSentence, position: number): string {
  return sentence.id ?? `${sentence.support}-${position}-${sentence.text.slice(0, 32)}`;
}

function formatBreakdown(summary: GroundingSummary, labels: GroundingMeterLabels): string {
  const parts: string[] = [];
  if (summary.supported > 0) {
    parts.push(`${summary.supported} ${supportWord("supported", summary.supported, labels)}`);
  }
  if (summary.partial > 0) {
    parts.push(`${summary.partial} ${supportWord("partial", summary.partial, labels)}`);
  }
  if (summary.unsupported > 0) {
    parts.push(`${summary.unsupported} ${supportWord("unsupported", summary.unsupported, labels)}`);
  }
  const uncheckedCount = summary.total - summary.checkedCount;
  if (uncheckedCount > 0) {
    parts.push(`${uncheckedCount} ${labels.unchecked}`);
  }
  return parts.join(" · ");
}

const HATCH_STYLE: React.CSSProperties = {
  backgroundColor: "var(--chatcn-red-bg)",
  backgroundImage:
    "repeating-linear-gradient(-45deg, color-mix(in oklch, var(--chatcn-red) 78%, transparent) 0 2px, transparent 2px 5px)",
};

function renderInlineEmphasis(text: string): React.ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  if (parts.length === 1) return text;
  let offset = 0;
  return parts.map((part) => {
    const tokenKey = `${offset}-${part.length}`;
    offset += part.length;
    return part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
      <strong className="font-semibold text-foreground" key={tokenKey}>
        {part.slice(2, -2)}
      </strong>
    ) : (
      <React.Fragment key={tokenKey}>{part}</React.Fragment>
    );
  });
}

function segmentToneClass(isChecked: boolean, isCheckingNow: boolean, support: GroundingSupport): string {
  if (!isChecked) return isCheckingNow ? "bg-brand-accent/35 motion-safe:animate-pulse" : "bg-chatcn-fill";
  if (support === "supported") return "bg-chatcn-fg";
  if (support === "partial") return "bg-chatcn-fg-faint";
  return "ring-1 ring-inset ring-chatcn-red/50";
}

function CompactGroundingMeter({
  breakdownText,
  className,
  labels,
  sentences,
  sharePct,
  summary,
  ...props
}: Omit<React.ComponentProps<"div">, "onSelect"> & {
  breakdownText: string;
  labels: GroundingMeterLabels;
  sentences: GroundedSentence[];
  sharePct: string | null;
  summary: GroundingSummary;
}) {
  const compactAria = sharePct
    ? `${sharePct} ${labels.grounded}${breakdownText ? `: ${breakdownText}` : ""}`
    : `${labels.checking}${breakdownText ? ` (${breakdownText})` : ""}`;

  return (
    <div
      aria-label={compactAria}
      className={cn(
        "chatcn-text-12 inline-flex min-w-0 items-center gap-2 rounded-full border border-chatcn-border bg-chatcn-card px-2.5 py-1 text-chatcn-fg-muted",
        className,
      )}
      data-slot="grounding-meter"
      data-variant="compact"
      role="img"
      {...props}
    >
      <span aria-hidden="true" className="flex h-2 w-16 shrink-0 gap-px overflow-hidden rounded-full">
        {sentences.map((sentence, idx) => {
          const isChecked = idx < summary.checkedCount;
          const isCheckingNow = !summary.complete && idx === summary.checkedCount;
          return (
            <span
              className={cn(
                "h-full transition-opacity duration-200 motion-reduce:transition-none",
                segmentToneClass(isChecked, isCheckingNow, sentence.support),
              )}
              key={sentenceKey(sentence, idx)}
              style={{
                flexGrow: segmentWeight(sentence.text),
                ...(isChecked && sentence.support === "unsupported" ? HATCH_STYLE : undefined),
              }}
            />
          );
        })}
      </span>
      <span className="font-medium text-chatcn-fg tabular-nums">
        {sharePct ? `${sharePct} ${labels.grounded}` : labels.checking}
      </span>
    </div>
  );
}

function GroundingSentenceDetail({
  className,
  displayedIndex,
  interactive = true,
  labels,
  onClose,
  sentence,
  total,
}: {
  className?: string;
  displayedIndex: number;
  interactive?: boolean;
  labels: GroundingMeterLabels;
  onClose?: () => void;
  sentence: GroundedSentence;
  total: number;
}) {
  const badgeTone =
    sentence.support === "supported"
      ? "bg-chatcn-green-bg text-chatcn-green"
      : sentence.support === "partial"
        ? "bg-chatcn-amber-bg text-chatcn-amber"
        : "bg-chatcn-red-bg text-chatcn-red";

  return (
    <div className={cn("rounded-chatcn-md border border-chatcn-border/80 bg-chatcn-inset px-3 py-2 text-xs", className)}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-medium text-chatcn-fg">
          <span className="font-mono text-[11px] text-chatcn-fg-subtle">
            {displayedIndex + 1}/{total}
          </span>
          <span className={cn("rounded px-1.5 py-0.5 text-[10px] font-semibold", badgeTone)}>
            {sentence.verdictLabel ?? supportWord(sentence.support, 1, labels)}
          </span>
        </span>
        <span className="flex flex-wrap items-center gap-1">
          {sentence.sources?.map((src) =>
            interactive && src.onClick ? (
              <button
                className="chatcn-focus rounded border border-chatcn-border bg-chatcn-card px-1.5 py-0.5 font-mono text-[10px] font-medium text-chatcn-fg hover:bg-chatcn-fill-hover"
                key={src.id}
                onClick={src.onClick}
                title={src.title}
                type="button"
              >
                [{src.label}]
              </button>
            ) : (
              <span
                className="rounded border border-chatcn-border bg-chatcn-card px-1.5 py-0.5 font-mono text-[10px] text-chatcn-fg-muted"
                key={src.id}
                title={src.title}
              >
                [{src.label}]
              </span>
            ),
          )}
          {interactive && sentence.suggestedSource?.onClick ? (
            <button
              className="chatcn-focus rounded border border-brand-accent/40 bg-brand-accent/10 px-1.5 py-0.5 font-mono text-[10px] font-medium text-chatcn-fg hover:bg-brand-accent/20"
              onClick={sentence.suggestedSource.onClick}
              title={sentence.suggestedSource.title}
              type="button"
            >
              Posible: [{sentence.suggestedSource.label}]
            </button>
          ) : null}
          {interactive && onClose ? (
            <button
              aria-label="Cerrar detalle de oración"
              className="chatcn-focus ml-0.5 inline-flex size-5 items-center justify-center rounded text-chatcn-fg-subtle hover:bg-chatcn-fill-hover hover:text-chatcn-fg"
              onClick={onClose}
              type="button"
            >
              <XIcon className="size-3" aria-hidden="true" />
            </button>
          ) : null}
        </span>
      </div>
      <p className="mt-1 text-chatcn-fg">{renderInlineEmphasis(sentence.text)}</p>
      {sentence.reason ? (
        <p className="mt-0.5 text-[11px] text-chatcn-fg-subtle">{sentence.reason}</p>
      ) : null}
    </div>
  );
}

function GroundingSegmentBar({
  displayedIndex,
  labels,
  onBlurSegment,
  onClickSegment,
  onEnterSegment,
  pinned,
  sentences,
  summary,
}: {
  displayedIndex: number | null;
  labels: GroundingMeterLabels;
  onBlurSegment: () => void;
  onClickSegment: (idx: number) => void;
  onEnterSegment: (idx: number) => void;
  pinned: number | null;
  sentences: GroundedSentence[];
  summary: GroundingSummary;
}) {
  return (
    <div
      aria-label={labels.meterLabel}
      className="mt-2 flex h-2 w-full items-stretch gap-0.5"
      role="group"
    >
      {sentences.map((sentence, idx) => {
        const isChecked = idx < summary.checkedCount;
        const isCheckingNow = !summary.complete && idx === summary.checkedCount;
        const isActive = displayedIndex === idx;
        const dimmed = displayedIndex !== null && !isActive;
        const supportText = isChecked
          ? sentence.verdictLabel ?? supportWord(sentence.support, 1, labels)
          : labels.unchecked;

        return (
          <button
            aria-current={isActive ? "true" : undefined}
            aria-label={labels.sentencePosition(idx + 1, sentences.length, supportText)}
            aria-pressed={pinned === idx}
            className={cn(
              "chatcn-focus relative min-w-1.5 rounded-[3px] transition-[opacity,transform,box-shadow] duration-200 motion-reduce:transition-none",
              isChecked ? "cursor-pointer" : "cursor-default",
              segmentToneClass(isChecked, isCheckingNow, sentence.support),
              isActive && "z-10 ring-2 ring-brand-accent ring-offset-1 ring-offset-chatcn-card",
              dimmed && "opacity-40",
            )}
            data-active={isActive ? "" : undefined}
            data-slot="grounding-segment"
            data-support={isChecked ? sentence.support : "unchecked"}
            disabled={!isChecked}
            key={sentenceKey(sentence, idx)}
            onBlur={onBlurSegment}
            onClick={() => onClickSegment(idx)}
            onFocus={() => onEnterSegment(idx)}
            onMouseEnter={() => onEnterSegment(idx)}
            style={{
              flexGrow: segmentWeight(sentence.text),
              ...(isChecked && sentence.support === "unsupported" ? HATCH_STYLE : undefined),
            }}
            type="button"
          />
        );
      })}
    </div>
  );
}

/* -------------------------------------------------------------------------------------------------
 * GroundingMeter
 * -----------------------------------------------------------------------------------------------*/

export interface GroundingMeterProps extends Omit<React.ComponentProps<"div">, "onSelect"> {
  sentences: GroundedSentence[];
  /** Number of sentences checked so far. Defaults to all sentences. */
  checked?: number;
  /** Currently highlighted sentence index (shared with GroundedText). */
  active?: number | null;
  onActiveChange?: (index: number | null) => void;
  /** Pinned sentence index whose detail card stays open inline (click/keyboard controlled). */
  pinned?: number | null;
  onPinnedChange?: (index: number | null) => void;
  /** Called when the user activates a segment (e.g. to scroll GroundedText to that sentence). */
  onSelect?: (index: number) => void;
  variant?: "full" | "compact";
  labels?: Partial<GroundingMeterLabels>;
  /** Quiet metadata shown on the right side of the full meter header (e.g. latency / judge model). */
  meta?: React.ReactNode;
}

export function GroundingMeter({
  sentences,
  checked,
  active: activeProp,
  onActiveChange,
  pinned: pinnedProp,
  onPinnedChange,
  onSelect,
  variant = "full",
  labels: labelsProp,
  meta,
  className,
  ...props
}: GroundingMeterProps) {
  const [uncontrolledActive, setUncontrolledActive] = React.useState<number | null>(null);
  const [uncontrolledPinned, setUncontrolledPinned] = React.useState<number | null>(null);
  const [hoveredSegment, setHoveredSegment] = React.useState<number | null>(null);
  const active = activeProp !== undefined ? activeProp : uncontrolledActive;
  const pinned = pinnedProp !== undefined ? pinnedProp : uncontrolledPinned;
  const setActive = React.useCallback(
    (next: number | null) => {
      if (activeProp === undefined) setUncontrolledActive(next);
      onActiveChange?.(next);
    },
    [activeProp, onActiveChange],
  );
  const setPinned = React.useCallback(
    (next: number | null) => {
      if (pinnedProp === undefined) setUncontrolledPinned(next);
      onPinnedChange?.(next);
    },
    [pinnedProp, onPinnedChange],
  );
  const displayedIndex = active ?? pinned;
  const labels = mergeLabels(labelsProp);
  const summary = React.useMemo(
    () => computeGroundingSummary(sentences, checked),
    [sentences, checked],
  );
  const sharePct = summary.share !== null ? `${Math.round(summary.share * 100)}%` : null;
  const breakdownText = formatBreakdown(summary, labels);

  if (variant === "compact") {
    return (
      <CompactGroundingMeter
        breakdownText={breakdownText}
        className={className}
        labels={labels}
        sentences={sentences}
        sharePct={sharePct}
        summary={summary}
        {...props}
      />
    );
  }

  const getCheckedSentence = (index: number | null) =>
    index !== null && index >= 0 && index < summary.checkedCount ? sentences[index] : null;
  const pinnedSentence = getCheckedSentence(pinned);
  const floatingIndex = hoveredSegment !== null && hoveredSegment !== pinned ? hoveredSegment : null;
  const floatingSentence = getCheckedSentence(floatingIndex);

  return (
    <div
      className={cn(
        "relative rounded-chatcn-lg border border-chatcn-border/80 bg-chatcn-card/70 px-3 py-2 text-chatcn-fg",
        className,
      )}
      data-slot="grounding-meter"
      data-variant="full"
      onMouseLeave={() => {
        setHoveredSegment(null);
        setActive(pinned);
      }}
      {...props}
    >
      {floatingSentence && floatingIndex !== null ? (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 bottom-full z-30 mb-1.5"
          data-slot="grounding-hover-preview"
        >
          <GroundingSentenceDetail
            className="border-chatcn-border bg-popover shadow-md"
            displayedIndex={floatingIndex}
            interactive={false}
            labels={labels}
            sentence={floatingSentence}
            total={sentences.length}
          />
        </div>
      ) : null}

      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <span className="chatcn-text-12 font-semibold text-chatcn-fg tabular-nums">
            {sharePct ? `${sharePct} ${labels.grounded}` : labels.checking}
          </span>
          {breakdownText ? (
            <span className="chatcn-text-12 text-chatcn-fg-subtle tabular-nums">
              {breakdownText}
            </span>
          ) : null}
        </div>
        {meta ? (
          <span className="text-[11px] text-chatcn-fg-subtle font-mono">{meta}</span>
        ) : null}
      </div>

      {/* Proportional segmented meter */}
      <GroundingSegmentBar
        displayedIndex={displayedIndex}
        labels={labels}
        onBlurSegment={() => {
          setHoveredSegment(null);
          setActive(pinned);
        }}
        onClickSegment={(idx) => {
          const next = pinned === idx ? null : idx;
          setPinned(next);
          setHoveredSegment(null);
          setActive(next);
          if (next !== null) onSelect?.(next);
        }}
        onEnterSegment={(idx) => {
          setHoveredSegment(idx);
          setActive(idx);
        }}
        pinned={pinned}
        sentences={sentences}
        summary={summary}
      />

      <div aria-live="polite" className={pinnedSentence ? "mt-2" : ""}>
        {pinnedSentence && pinned !== null ? (
          <GroundingSentenceDetail
            displayedIndex={pinned}
            labels={labels}
            onClose={() => {
              setPinned(null);
              setActive(null);
            }}
            sentence={pinnedSentence}
            total={sentences.length}
          />
        ) : null}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------------------------------
 * GroundedText
 * -----------------------------------------------------------------------------------------------*/

export interface GroundedTextProps extends Omit<React.ComponentProps<"div">, "children"> {
  sentences: GroundedSentence[];
  /** Sentences checked so far. Defaults to all. */
  checked?: number;
  active?: number | null;
  onActiveChange?: (index: number | null) => void;
  labels?: Partial<GroundingMeterLabels>;
  /** Optional prefix used to give each sentence span an id for scroll-to-sentence navigation. */
  sentenceIdPrefix?: string;
}

export function GroundedText({
  sentences,
  checked,
  active: activeProp,
  onActiveChange,
  labels: labelsProp,
  sentenceIdPrefix,
  className,
  ...props
}: GroundedTextProps) {
  const [uncontrolledActive, setUncontrolledActive] = React.useState<number | null>(null);
  const active = activeProp !== undefined ? activeProp : uncontrolledActive;
  const setActive = React.useCallback(
    (next: number | null) => {
      if (activeProp === undefined) setUncontrolledActive(next);
      onActiveChange?.(next);
    },
    [activeProp, onActiveChange],
  );

  const labels = mergeLabels(labelsProp);
  const checkedCount =
    checked === undefined
      ? sentences.length
      : Math.max(0, Math.min(sentences.length, Math.floor(checked)));

  // Group sentences into paragraphs using `paragraphBreak` so prose flows naturally.
  const paragraphs: Array<Array<{ sentence: GroundedSentence; index: number }>> = [];
  sentences.forEach((sentence, index) => {
    if (paragraphs.length === 0 || sentence.paragraphBreak) {
      paragraphs.push([{ sentence, index }]);
    } else {
      paragraphs[paragraphs.length - 1].push({ sentence, index });
    }
  });

  return (
    <div
      className={cn("space-y-3", className)}
      data-slot="grounded-text"
      onMouseLeave={() => setActive(null)}
      {...props}
    >
      {paragraphs.map((group) => (
        <p className="my-0" key={sentenceKey(group[0].sentence, group[0].index)}>
          {group.map(({ sentence, index }, sIdx) => {
            const isChecked = index < checkedCount;
            const isCheckingNow = checked !== undefined && index === checkedCount;
            const isActive = active === index;
            const supportLabel = isChecked
              ? sentence.verdictLabel ?? supportWord(sentence.support, 1, labels)
              : labels.unchecked;

            return (
              <React.Fragment key={sentenceKey(sentence, index)}>
                {sIdx > 0 ? " " : null}
                <span
                  className={cn(
                    "scroll-mt-24 rounded-sm px-0.5 -mx-0.5 transition-[background-color,opacity,text-decoration-color] duration-200 motion-reduce:transition-none",
                    isCheckingNow && "bg-brand-accent/10",
                    isChecked &&
                      sentence.support === "partial" &&
                      "underline decoration-dotted decoration-chatcn-fg-subtle decoration-[1.5px] underline-offset-[5px]",
                    isChecked &&
                      sentence.support === "unsupported" &&
                      "underline decoration-wavy decoration-chatcn-red decoration-[1.5px] underline-offset-[5px]",
                    isActive &&
                      (sentence.support === "unsupported"
                        ? "bg-chatcn-red-bg"
                        : sentence.support === "partial"
                          ? "bg-chatcn-amber-bg"
                          : "bg-brand-accent/12"),
                  )}
                  data-active={isActive ? "" : undefined}
                  data-grounded-sentence={index}
                  data-support={isChecked ? sentence.support : "unchecked"}
                  id={sentenceIdPrefix ? `${sentenceIdPrefix}-${index}` : undefined}
                  onMouseEnter={() => {
                    if (isChecked) setActive(index);
                  }}
                >
                  {renderInlineEmphasis(sentence.text)}
                  {isChecked && sentence.sources && sentence.sources.length > 0 ? (
                    <span className="ms-1 inline-flex items-baseline gap-1 align-baseline font-sans">
                      {sentence.sources.map((src) =>
                        src.onClick ? (
                          <button
                            aria-label={`Fuente ${src.label} (${supportLabel})${src.title ? `: ${src.title}` : ""}`}
                            className={cn(
                              "chatcn-focus inline-flex min-h-5 min-w-5 -translate-y-px items-center justify-center rounded border px-1 text-[11px] font-semibold leading-none tabular-nums transition-colors",
                              sentence.support === "partial"
                                ? "border-chatcn-amber-border bg-chatcn-amber-bg text-chatcn-amber hover:brightness-95"
                                : "border-chatcn-border bg-chatcn-fill text-chatcn-fg-muted hover:border-brand-accent hover:bg-brand-accent hover:text-brand-accent-foreground",
                            )}
                            key={src.id}
                            onClick={src.onClick}
                            onFocus={() => setActive(index)}
                            title={src.title ? `${src.title} · ${supportLabel}` : supportLabel}
                            type="button"
                          >
                            {src.label}
                          </button>
                        ) : (
                          <span
                            aria-label={`Fuente ${src.label} (${supportLabel})`}
                            className="inline-flex min-h-5 min-w-5 -translate-y-px items-center justify-center rounded border border-chatcn-border bg-chatcn-fill px-1 text-[11px] font-semibold leading-none text-chatcn-fg-muted tabular-nums"
                            key={src.id}
                            title={src.title}
                          >
                            {src.label}
                          </span>
                        ),
                      )}
                    </span>
                  ) : null}
                  {isChecked && sentence.support === "unsupported" ? (
                    <span
                      className="ms-1.5 inline-flex -translate-y-px items-center rounded border border-chatcn-red-border bg-chatcn-red-bg px-1.5 py-0.5 font-sans text-[10px] font-semibold leading-none text-chatcn-red"
                      title={sentence.reason}
                    >
                      {labels.noSource}
                    </span>
                  ) : null}
                </span>
              </React.Fragment>
            );
          })}
        </p>
      ))}
    </div>
  );
}
