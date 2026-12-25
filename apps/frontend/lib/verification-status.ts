import type {
  CitationClaimVerdict,
  CitationVerdictKind,
  CitationVerificationState,
} from "@/lib/validation/citation-verification";

/** Verdicts the backend counts in `flagged_count` (citation_verifier.py). */
export const FLAGGED_VERDICTS: ReadonlySet<CitationVerdictKind> = new Set([
  "contradicted",
  "insufficient_evidence",
  "missing_citation",
  "unknown_citation",
]);

export function isFlaggedVerdict(verdict: CitationVerdictKind) {
  return FLAGGED_VERDICTS.has(verdict);
}

export type AnswerTrustStatus =
  | { kind: "no-sources" }
  | { kind: "checking" }
  | { kind: "unavailable" }
  | { kind: "flagged"; flagged: number; total: number }
  | { kind: "partial"; unchecked: number; total: number }
  | { kind: "verified"; total: number }
  | { kind: "no-claims" };

/**
 * Derives what the answer header may honestly claim. Only a finished
 * verification report with every claim supported earns "verified".
 */
export function getAnswerTrustStatus(
  citationCount: number,
  verification: CitationVerificationState | undefined,
  uncoveredCitedCount = 0,
): AnswerTrustStatus {
  if (citationCount === 0) return { kind: "no-sources" };
  if (!verification || verification.status === "loading") {
    return { kind: "checking" };
  }
  if (verification.status === "error") return { kind: "unavailable" };

  const report = verification.data;
  const total = report.claims.length;
  if (total === 0) return { kind: "no-claims" };
  if (report.flagged_count > 0) {
    return { kind: "flagged", flagged: report.flagged_count, total };
  }
  const unchecked = report.unchecked_count + uncoveredCitedCount;
  if (unchecked > 0) {
    return { kind: "partial", unchecked, total };
  }
  return { kind: "verified", total };
}

const MARKER_PATTERN = /\[(S\d+)\]/g;

/**
 * Rewrites the `[Sx]` markers that belong to a flagged claim into `[Sx!i]`,
 * where `i` is the claim index in the report, so the markdown renderer can
 * style exactly those markers.
 *
 * Claim offsets index into the trimmed answer (that is what chat-page posts
 * to /verify-citations). A marker is only tagged when the claim's span
 * really contains it, so an offset mismatch degrades to "no inline flag"
 * instead of flagging the wrong marker. Labels that are not among the
 * streamed citations stay untouched: the renderer shows them as plain text.
 */
export function annotateFlaggedMarkers(
  text: string,
  claims: readonly CitationClaimVerdict[],
  knownLabels: ReadonlySet<string>,
): string {
  const flagged = claims
    .map((claim, index) => ({ claim, index }))
    .filter(({ claim }) => isFlaggedVerdict(claim.verdict));
  if (flagged.length === 0) return text;

  const leading = text.length - text.trimStart().length;
  const answer = text.trim();

  return text.replace(MARKER_PATTERN, (marker, label: string, offset: number) => {
    if (!knownLabels.has(label)) return marker;
    const position = offset - leading;
    if (position < 0 || position >= answer.length) return marker;
    const hit = flagged.find(
      ({ claim }) =>
        claim.start <= position &&
        position < claim.end &&
        answer.slice(claim.start, claim.end).includes(marker),
    );
    return hit ? `[${label}!${hit.index}]` : marker;
  });
}

export interface UncoveredText {
  /** Lines or parts of lines with real content that no claim in the report covers. */
  segments: string[];
  /** How many of those carry a citation, so readers would take them as checked. */
  citedCount: number;
}

/**
 * Finds answer text that the verification report does not cover. The verifier skips
 * headings, short items and some advice, and that text must still reach the reader.
 * Offsets come from Python, so they count code points of the trimmed answer.
 */
export function findUncoveredText(
  text: string,
  claims: ReadonlyArray<Pick<CitationClaimVerdict, "start" | "end">>,
): UncoveredText {
  const chars = Array.from(text.trim());
  for (const { start, end } of claims) {
    for (let i = start; i < Math.min(end, chars.length); i += 1) {
      if (chars[i] !== "\n") chars[i] = "\0";
    }
  }
  const segments = chars
    .join("")
    .split(/[\0\n]+/)
    .map((segment) => segment.replace(/^\s*[-*•]\s+/, "").trim())
    .filter(Boolean);
  return { segments, citedCount: segments.filter((segment) => /\[S\d+\]/.test(segment)).length };
}
