import { z } from "zod";

export const extractedMedicinePackageSchema = z.object({
  brand_name: z.string().default(""),
  active_ingredient: z.string().default(""),
  secondary_ingredients: z.array(z.string()).default([]),
  strength: z.string().default(""),
  formulation: z.string().default(""),
  registration_number: z.string().default(""),
  quality_issues: z.array(z.string()).default([]),
  confidence: z.enum(["high", "medium", "low"]).default("medium"),
  notes: z.string().default(""),
});

export const packageCandidateMatchSchema = z.object({
  document_id: z.number().int(),
  doc_hash: z.string(),
  filename: z.string(),
  display_name: z.string(),
  active_ingredient: z.string(),
  secondary_ingredients: z.array(z.string()).default([]),
  formulation: z.string().default(""),
  strength: z.string().default(""),
  is_combination: z.boolean().default(false),
  has_reviewed_card: z.boolean().default(false),
  score: z.number(),
  match_reasons: z.array(z.string()).default([]),
});

export const photoIdentifyResponseSchema = z.object({
  match_status: z.enum(["exact_candidate", "needs_confirmation", "not_in_corpus"]),
  extracted: extractedMedicinePackageSchema,
  candidates: z.array(packageCandidateMatchSchema).default([]),
  guidance: z.string(),
  metadata_stripped: z.boolean().default(true),
  retained: z.boolean().default(false),
  elapsed_ms: z.number(),
  estimated_cost_usd: z.number().nullable().optional(),
  vision_model: z.string(),
});

export type ExtractedMedicinePackage = z.infer<typeof extractedMedicinePackageSchema>;
export type PackageCandidateMatch = z.infer<typeof packageCandidateMatchSchema>;
export type PhotoIdentifyResponse = z.infer<typeof photoIdentifyResponseSchema>;

export const QUALITY_ISSUE_LABELS: Record<string, string> = {
  blur: "Imagen borrosa",
  glare: "Reflejo de luz",
  partial_label: "Etiqueta parcial",
  missing_strength: "Concentración no visible",
  back_side_only: "Cara posterior",
  non_medicine_image: "No parece empaque médico",
};
