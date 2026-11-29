import { z } from "zod";

export const feedbackReasonSchema = z.enum([
  "wrong_source",
  "wrong_dosage",
  "missing_evidence",
  "unsafe_or_misleading",
  "other",
]);

export const feedbackStatusSchema = z.enum(["draft", "approved", "rejected"]);

export const feedbackCitationRefSchema = z.object({
  label: z.string(),
  chunk_id: z.string().default(""),
  document_id: z.string().default(""),
  document_version: z.string().default(""),
  filename: z.string().default(""),
  page: z.number().int().nullable().optional(),
});

export const expectedSourceRefSchema = z.object({
  filename: z.string(),
  page: z.number().int().nullable().optional(),
});

export const feedbackDraftSchema = z.object({
  id: z.number().int(),
  turn_id: z.string(),
  fingerprint: z.string(),
  report_count: z.number().int(),
  status: feedbackStatusSchema,
  reason_category: feedbackReasonSchema,
  user_comment: z.string().default(""),
  question: z.string(),
  redacted_question: z.string(),
  pii_redactions: z.array(z.string()).default([]),
  observed_answer: z.string(),
  observed_citations: z.array(feedbackCitationRefSchema).default([]),
  case_category: z.enum(["standalone", "followup", "multi_medicine", "out_of_domain"]),
  expected_refusal: z.boolean().default(false),
  expected_sources: z.array(expectedSourceRefSchema).default([]),
  reference_answer: z.string().default(""),
  rejection_reason: z.string().nullable().optional(),
  dataset_split: z.string().default("regression_feedback"),
  promoted_case_id: z.string().nullable().optional(),
  created_at: z.string().nullable().optional(),
  updated_at: z.string().nullable().optional(),
  reviewed_at: z.string().nullable().optional(),
});

export const feedbackMetricsSchema = z.object({
  total_drafts: z.number().int(),
  pending_count: z.number().int(),
  approved_count: z.number().int(),
  rejected_count: z.number().int(),
  total_reports: z.number().int(),
  duplicate_reports: z.number().int(),
  duplicate_rate: z.number(),
  approval_rate: z.number().nullable(),
  median_review_seconds: z.number().nullable(),
});

export const feedbackListResponseSchema = z.object({
  drafts: z.array(feedbackDraftSchema),
  metrics: feedbackMetricsSchema,
});

export const feedbackSubmitResponseSchema = z.object({
  draft: feedbackDraftSchema,
  deduplicated: z.boolean(),
  merged_duplicate: z.boolean(),
});

export const feedbackReplayResponseSchema = z.object({
  evaluation: z.object({
    case_id: z.string(),
    generated_answer: z.string(),
    faithfulness: z.number().nullable().optional(),
    context_precision: z.number().nullable().optional(),
    context_recall: z.number().nullable().optional(),
    response_relevancy: z.number().nullable().optional(),
    retrieval_ms: z.number().nullable().optional(),
    passed_refusal: z.boolean().nullable().optional(),
  }),
});

export type FeedbackReason = z.infer<typeof feedbackReasonSchema>;
export type FeedbackStatus = z.infer<typeof feedbackStatusSchema>;
export type FeedbackDraft = z.infer<typeof feedbackDraftSchema>;
export type FeedbackMetrics = z.infer<typeof feedbackMetricsSchema>;
export type FeedbackReplayEval = z.infer<
  typeof feedbackReplayResponseSchema
>["evaluation"];

export const FEEDBACK_REASON_LABELS: Record<FeedbackReason, string> = {
  wrong_source: "Fuente incorrecta",
  wrong_dosage: "Dosis incorrecta",
  missing_evidence: "Falta evidencia",
  unsafe_or_misleading: "Riesgoso o confuso",
  other: "Otro",
};
