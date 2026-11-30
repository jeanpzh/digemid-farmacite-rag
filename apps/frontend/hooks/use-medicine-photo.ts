"use client";

import { useState } from "react";

import type { FileRejection } from "@/hooks/use-chatcn-file-drop";
import {
  photoIdentifyResponseSchema,
  type PackageCandidateMatch,
  type PhotoIdentifyResponse,
} from "@/lib/validation/medicine-photo";

export type PhotoEdits = {
  ingredient: string;
  strength: string;
  formulation: string;
  registration: string;
};

const EMPTY_EDITS: PhotoEdits = {
  ingredient: "",
  strength: "",
  formulation: "",
  registration: "",
};

function formatPhotoRejection(rejection: FileRejection): string {
  if (rejection.reason === "size") {
    return `${rejection.file.name} supera el límite de 6 MB para fotos del empaque.`;
  }
  if (rejection.reason === "count") {
    return "Suelta solo una foto del empaque a la vez.";
  }
  return `${rejection.file.name}: solo se aceptan imágenes JPG, PNG o WebP.`;
}

export function useMedicinePhoto() {
  const [photoBusy, setPhotoBusy] = useState(false);
  const [rematchBusy, setRematchBusy] = useState(false);
  const [photoError, setPhotoError] = useState<string | null>(null);
  const [photoResult, setPhotoResult] = useState<PhotoIdentifyResponse | null>(null);
  const [confirmedProduct, setConfirmedProduct] = useState<PackageCandidateMatch | null>(null);
  const [edits, setEdits] = useState<PhotoEdits>(EMPTY_EDITS);

  function clearPhotoFlow() {
    setPhotoResult(null);
    setConfirmedProduct(null);
    setPhotoError(null);
  }

  async function identifyPhoto(file: File) {
    setPhotoBusy(true);
    setPhotoError(null);
    setConfirmedProduct(null);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch("/api/v1/medicine-photo/identify", { method: "POST", body: formData });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || `No se pudo analizar la foto (${res.status}).`);
      }
      const parsed = photoIdentifyResponseSchema.parse(await res.json());
      setPhotoResult(parsed);
      setEdits({
        ingredient: parsed.extracted.active_ingredient,
        strength: parsed.extracted.strength,
        formulation: parsed.extracted.formulation,
        registration: parsed.extracted.registration_number,
      });
    } catch (err) {
      setPhotoError(err instanceof Error ? err.message : "Error analizando la foto.");
    } finally {
      setPhotoBusy(false);
    }
  }

  function handlePhotoReject(rejections: FileRejection[]) {
    const first = rejections[0];
    if (first) setPhotoError(formatPhotoRejection(first));
  }

  async function handleRematch() {
    if (!photoResult) return;
    setRematchBusy(true);
    setPhotoError(null);
    try {
      const res = await fetch("/api/v1/medicine-photo/rematch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...photoResult.extracted,
          active_ingredient: edits.ingredient.trim(),
          strength: edits.strength.trim(),
          formulation: edits.formulation.trim(),
          registration_number: edits.registration.trim(),
          quality_issues: [],
          confidence: "high",
        }),
      });
      if (!res.ok) throw new Error(`No se pudo re-buscar el producto (${res.status}).`);
      setPhotoResult(photoIdentifyResponseSchema.parse(await res.json()));
    } catch (err) {
      setPhotoError(err instanceof Error ? err.message : "Error re-buscando en DIGEMID.");
    } finally {
      setRematchBusy(false);
    }
  }

  return {
    clearPhotoFlow,
    confirmedProduct,
    edits,
    handlePhotoReject,
    handleRematch,
    identifyPhoto,
    photoBusy,
    photoError,
    photoResult,
    rematchBusy,
    setConfirmedProduct,
    setPhotoError,
    updateEdits: (patch: Partial<PhotoEdits>) => setEdits((prev) => ({ ...prev, ...patch })),
  };
}
