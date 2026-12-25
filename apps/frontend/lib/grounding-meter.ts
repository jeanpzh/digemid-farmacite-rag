import type { CitationVerdictKind } from "@/lib/validation/citation-verification";

export type GroundingSupport = "supported" | "partial" | "unsupported";

export interface GroundingSourceRef {
  id: string;
  label: string;
  title?: string;
  onClick?: () => void;
}

export interface GroundedSentence {
  id?: string;
  text: string;
  support: GroundingSupport;
  reason?: string;
  sources?: GroundingSourceRef[];
  suggestedSource?: GroundingSourceRef;
  verdictLabel?: string;
  /** True when this sentence starts a new paragraph/line relative to the previous one. */
  paragraphBreak?: boolean;
}

export interface GroundingSummary {
  total: number;
  checkedCount: number;
  complete: boolean;
  supported: number;
  partial: number;
  unsupported: number;
  /** 0..1 share counting partial sentences as half, or null while checking or empty. */
  share: number | null;
}

export function mapVerdictToSupport(verdict: CitationVerdictKind): GroundingSupport | null {
  switch (verdict) {
    case "supported":
      return "supported";
    case "insufficient_evidence":
      return "partial";
    case "contradicted":
    case "missing_citation":
    case "unknown_citation":
      return "unsupported";
    case "unchecked":
      return null;
  }
}

export function segmentWeight(text: string): number {
  return Math.max(16, text.trim().length);
}

export function computeGroundingSummary(
  sentences: ReadonlyArray<Pick<GroundedSentence, "support">>,
  checked?: number,
): GroundingSummary {
  const total = sentences.length;
  const checkedCount =
    checked === undefined ? total : Math.max(0, Math.min(total, Math.floor(checked)));
  let supported = 0;
  let partial = 0;
  let unsupported = 0;

  for (let i = 0; i < checkedCount; i += 1) {
    const support = sentences[i].support;
    if (support === "supported") supported += 1;
    else if (support === "partial") partial += 1;
    else unsupported += 1;
  }

  const complete = total > 0 && checkedCount >= total;
  const share = complete ? (supported + partial * 0.5) / total : null;

  return {
    total,
    checkedCount,
    complete,
    supported,
    partial,
    unsupported,
    share,
  };
}

/** Lightweight client-side sentence split used only while verification is still running. */
export function splitDraftSentences(text: string): GroundedSentence[] {
  const cleaned = text.replace(/\s*\[S\d+\]/g, "").trim();
  if (!cleaned) return [];
  const parts = cleaned
    .split(/(?<=[.!?])\s+|\n+/)
    .map((part) => part.replace(/^[-*•]\s+/, "").trim())
    .filter((part) => part.length >= 12);
  return (parts.length > 0 ? parts : [cleaned]).map((sentence, idx) => ({
    id: `draft-${idx}-${sentence.slice(0, 24)}`,
    text: sentence,
    support: "supported",
  }));
}
