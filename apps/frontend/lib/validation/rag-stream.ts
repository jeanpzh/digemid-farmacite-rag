import type { UIDataPartSchemas } from "ai";
import { z } from "zod";

export const citationSourceSchema = z.object({
  documentId: z.string(),
  documentVersion: z.string(),
  chunkId: z.string(),
  filename: z.string(),
  url: z.url().nullable(),
});

export const citationLocationSchema = z.object({
  page: z.number().int(),
  pageLabel: z.string().nullable(),
  totalPages: z.number().int().nullable(),
  startIndex: z.number().int(),
  endIndex: z.number().int(),
});

export const citationSchema = z.object({
  id: z.string(),
  label: z.string().regex(/^S\d+$/),
  source: citationSourceSchema,
  location: citationLocationSchema,
  excerpt: z.string(),
});

export const retrievalStatusSchema = z.object({
  phase: z.literal("retrieval"),
  state: z.enum(["active", "complete", "error"]),
  label: z.string(),
});

export const modelUsageSchema = z.object({
  stage: z.enum(["router", "answer", "rerank", "triage"]),
  provider: z.string(),
  model: z.string(),
  input_tokens: z.number().int().nonnegative().nullable().optional(),
  output_tokens: z.number().int().nonnegative().nullable().optional(),
  requests: z.number().int().nonnegative().nullable().optional(),
});

export const safetyContactSchema = z.object({
  label: z.string(),
  number: z.string(),
});

export const safetyTriageSchema = z.object({
  level: z.enum(["caution", "urgent"]),
  category: z.string(),
  title: z.string(),
  message: z.string(),
  reason: z.string(),
  emergency_contacts: z.array(safetyContactSchema).default([]),
  decision_ms: z.number().default(0),
});

export const turnMetricsSchema = z.object({
  durations_ms: z.record(z.string(), z.number()).default({}),
  marks_ms: z.record(z.string(), z.number()).default({}),
  usage: z.array(modelUsageSchema).default([]),
  estimated_cost_usd: z.number().nullable().optional(),
  pricing_date: z.string().nullable().optional(),
  cache_status: z.enum(["miss", "exact_hit", "semantic_hit", "bypass"]).nullable().optional(),
  answer_source: z.enum(["rag", "cache", "medicine_card", "safety_triage"]).nullable().optional(),
});

export type Citation = z.infer<typeof citationSchema>;
export type RetrievalStatus = z.infer<typeof retrievalStatusSchema>;
export type ModelUsage = z.infer<typeof modelUsageSchema>;
export type SafetyTriage = z.infer<typeof safetyTriageSchema>;
export type TurnMetrics = z.infer<typeof turnMetricsSchema>;

export type RagDataParts = {
  status: RetrievalStatus;
  safety: SafetyTriage;
  citation: Citation;
  metrics: TurnMetrics;
};

export const ragDataPartSchemas: UIDataPartSchemas = {
  "data-status": retrievalStatusSchema,
  "data-safety": safetyTriageSchema,
  "data-citation": citationSchema,
  "data-metrics": turnMetricsSchema,
};
