import { z } from "zod";

export const citationVerdictKindSchema = z.enum([
  "supported",
  "contradicted",
  "insufficient_evidence",
  "missing_citation",
  "unknown_citation",
  "unchecked",
]);

export const citationClaimVerdictSchema = z.object({
  claim: z.string(),
  start: z.number().int().nonnegative(),
  end: z.number().int().nonnegative(),
  cited_labels: z.array(z.string()).default([]),
  resolved_chunk_ids: z.array(z.string()).default([]),
  verdict: citationVerdictKindSchema,
  reason: z.string(),
  suggested_label: z.string().nullable().optional(),
});

export const citationVerificationReportSchema = z.object({
  claims: z.array(citationClaimVerdictSchema).default([]),
  supported_count: z.number().int().nonnegative().default(0),
  flagged_count: z.number().int().nonnegative().default(0),
  missing_citation_count: z.number().int().nonnegative().default(0),
  unknown_citation_count: z.number().int().nonnegative().default(0),
  unchecked_count: z.number().int().nonnegative().default(0),
  attribution_precision: z.number().nullable().optional(),
  judge_model: z.string().default(""),
  latency_ms: z.number().default(0),
});

export type CitationVerdictKind = z.infer<typeof citationVerdictKindSchema>;
export type CitationClaimVerdict = z.infer<typeof citationClaimVerdictSchema>;
export type CitationVerificationReport = z.infer<
  typeof citationVerificationReportSchema
>;

export type CitationVerificationState =
  | { status: "loading" }
  | { status: "ready"; data: CitationVerificationReport }
  | { status: "error"; message: string };
