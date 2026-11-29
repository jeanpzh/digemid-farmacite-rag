import { z } from "zod";

export const medicineCardStatusSchema = z.enum(["draft", "reviewed", "stale"]);
export const medicineFieldTypeSchema = z.enum([
  "active_ingredient",
  "max_daily_dose",
  "contraindications",
  "pregnancy",
  "interactions",
  "dosage",
]);
export const medicineFieldStatusSchema = z.enum([
  "candidate",
  "reviewed",
  "missing",
  "conflicting",
  "stale",
]);
export const medicinePopulationSchema = z.enum([
  "general",
  "adultos",
  "pediatrico",
  "embarazo",
  "lactancia",
  "adulto_mayor",
]);

export const medicineCardFieldSchema = z.object({
  id: z.number().int(),
  card_id: z.number().int(),
  field_type: medicineFieldTypeSchema,
  population: medicinePopulationSchema,
  status: medicineFieldStatusSchema,
  value_text: z.string().nullable(),
  numeric_value: z.number().nullable(),
  unit: z.string().nullable(),
  qualifier: z.string().nullable(),
  source_document_id: z.number().int(),
  source_doc_hash: z.string(),
  source_filename: z.string(),
  source_page: z.number().int(),
  source_chunk_id: z.string().nullable(),
  source_excerpt: z.string(),
  reviewer_note: z.string().nullable(),
  reviewed_by: z.string().nullable(),
  reviewed_at: z.string().nullable(),
  updated_at: z.string().nullable(),
});

export const medicineCardCountsSchema = z.object({
  total: z.number().int(),
  reviewed: z.number().int(),
  candidate: z.number().int(),
  missing: z.number().int(),
  conflicting: z.number().int(),
});

export const medicineCardSummarySchema = z.object({
  id: z.number().int(),
  document_id: z.number().int(),
  doc_hash: z.string(),
  filename: z.string(),
  product_key: z.string(),
  display_name: z.string(),
  active_ingredient: z.string(),
  secondary_ingredients: z.array(z.string()),
  formulation: z.string(),
  strength: z.string(),
  is_combination: z.boolean(),
  status: medicineCardStatusSchema,
  extractor_version: z.string(),
  document_publication: z.string(),
  source_url: z.string().nullable(),
  reviewed_by: z.string().nullable(),
  reviewed_at: z.string().nullable(),
  created_at: z.string().nullable(),
  updated_at: z.string().nullable(),
  counts: medicineCardCountsSchema,
});

export const medicineCardDetailSchema = medicineCardSummarySchema.extend({
  fields: z.array(medicineCardFieldSchema),
});

export const medicineCardListResponseSchema = z.object({
  cards: z.array(medicineCardSummarySchema),
  total: z.number().int(),
});

export const extractableDocumentSchema = z.object({
  document_id: z.number().int(),
  filename: z.string(),
  doc_hash: z.string(),
  source_url: z.string().nullable(),
  card_id: z.number().int().nullable(),
  display_name: z.string().nullable(),
  card_status: medicineCardStatusSchema.nullable(),
  card_updated_at: z.string().nullable(),
});

export const extractableDocumentsResponseSchema = z.object({
  documents: z.array(extractableDocumentSchema),
  total: z.number().int(),
});

export type MedicineCardSummary = z.infer<typeof medicineCardSummarySchema>;
export type MedicineCardDetail = z.infer<typeof medicineCardDetailSchema>;
export type MedicineCardField = z.infer<typeof medicineCardFieldSchema>;
export type ExtractableDocument = z.infer<typeof extractableDocumentSchema>;
export type MedicineFieldType = z.infer<typeof medicineFieldTypeSchema>;
export type MedicineFieldStatus = z.infer<typeof medicineFieldStatusSchema>;

export const FIELD_TYPE_LABELS: Record<MedicineFieldType, string> = {
  active_ingredient: "Principio activo",
  max_daily_dose: "Dosis máxima diaria",
  dosage: "Posología",
  contraindications: "Contraindicaciones",
  pregnancy: "Embarazo y lactancia",
  interactions: "Interacciones",
};

export const POPULATION_LABELS: Record<string, string> = {
  general: "General",
  adultos: "Adultos",
  pediatrico: "Pediátrico",
  embarazo: "Embarazo",
  lactancia: "Lactancia",
  adulto_mayor: "Adulto mayor",
};

export const FIELD_STATUS_LABELS: Record<MedicineFieldStatus, string> = {
  reviewed: "Verificado",
  candidate: "Pendiente revisión",
  missing: "Sin dato en inserto",
  conflicting: "En conflicto",
  stale: "Obsoleto",
};
