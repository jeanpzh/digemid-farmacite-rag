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

export const comparisonCellSchema = z.object({
  status: z.enum(["cited", "unavailable", "ambiguous", "conflicting"]),
  value: z.string().default(""),
  qualifier: z.string().nullable().optional(),
  citation_label: z.string().nullable().optional(),
  source_page: z.number().int().nullable().optional(),
  reason: z.string().nullable().optional(),
});

export const comparisonRowSchema = z.object({
  field_key: z.string(),
  label: z.string(),
  left: comparisonCellSchema,
  right: comparisonCellSchema,
});

export const comparedProductSchema = z.object({
  query: z.string(),
  display_name: z.string(),
  active_ingredient: z.string().default(""),
  formulation: z.string().default(""),
  strength: z.string().default(""),
  document_id: z.string().nullable().optional(),
  doc_hash: z.string().nullable().optional(),
  filename: z.string().nullable().optional(),
  source_mode: z.enum(["medicine_card", "retrieval", "ambiguous", "unresolved"]),
  ambiguity_options: z.array(z.string()).default([]),
});

export const comparisonReadySchema = z.object({
  left: comparedProductSchema,
  right: comparedProductSchema,
  rows: z.array(comparisonRowSchema).default([]),
  population_focus: z.string().default("general"),
  disclaimer: z.string().nullable().optional(),
});

export const turnMetricsSchema = z.object({
  durations_ms: z.record(z.string(), z.number()).default({}),
  marks_ms: z.record(z.string(), z.number()).default({}),
  usage: z.array(modelUsageSchema).default([]),
  estimated_cost_usd: z.number().nullable().optional(),
  pricing_date: z.string().nullable().optional(),
  cache_status: z.enum(["miss", "exact_hit", "semantic_hit", "bypass"]).nullable().optional(),
  answer_source: z
    .enum(["rag", "cache", "medicine_card", "comparison", "safety_triage"])
    .nullable()
    .optional(),
  language: z.enum(["es", "quz"]).nullable().optional(),
  reading_level: z.enum(["standard", "plain"]).nullable().optional(),
  rewritten_query: z.string().nullable().optional(),
});

export type Citation = z.infer<typeof citationSchema>;
export type RetrievalStatus = z.infer<typeof retrievalStatusSchema>;
export type ModelUsage = z.infer<typeof modelUsageSchema>;
export type SafetyTriage = z.infer<typeof safetyTriageSchema>;
export type ComparisonCell = z.infer<typeof comparisonCellSchema>;
export type ComparisonRow = z.infer<typeof comparisonRowSchema>;
export type ComparedProduct = z.infer<typeof comparedProductSchema>;
export type ComparisonReady = z.infer<typeof comparisonReadySchema>;
export type TurnMetrics = z.infer<typeof turnMetricsSchema>;

export type RagDataParts = {
  status: RetrievalStatus;
  safety: SafetyTriage;
  citation: Citation;
  comparison: ComparisonReady;
  metrics: TurnMetrics;
};

export const ragDataPartSchemas: UIDataPartSchemas = {
  "data-status": retrievalStatusSchema,
  "data-safety": safetyTriageSchema,
  "data-citation": citationSchema,
  "data-comparison": comparisonReadySchema,
  "data-metrics": turnMetricsSchema,
};
