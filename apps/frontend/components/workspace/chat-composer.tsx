"use client";

import {
  AlertTriangleIcon,
  CameraIcon,
  CheckCircle2Icon,
  Loader2Icon,
  MicIcon,
  SquareIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
  XIcon,
} from "lucide-react";
import { useRef, useState, type ChangeEvent, type ComponentProps } from "react";

import {
  PromptInput,
  PromptInputSubmit,
  PromptInputTextarea,
} from "@/components/ai-elements/prompt-input";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
import { useVoiceRecording } from "@/hooks/use-voice-recording";
import type { VoiceStatus } from "@/lib/voice-audio";
import { useWorkspace } from "@/components/workspace/workspace-provider";
import { formatCostUsd, formatDurationMs } from "@/lib/turn-metrics";
import { cn } from "@/lib/utils";
import {
  QUALITY_ISSUE_LABELS,
  photoIdentifyResponseSchema,
  type PackageCandidateMatch,
  type PhotoIdentifyResponse,
} from "@/lib/validation/medicine-photo";

const QUICK_PHOTO_QUESTIONS = [
  {
    label: "Dosis máxima diaria",
    template: (name: string) => `¿Cuál es la dosis máxima diaria de ${name} en adultos?`,
  },
  {
    label: "Contraindicaciones",
    template: (name: string) => `¿Cuáles son las contraindicaciones de ${name}?`,
  },
  {
    label: "Embarazo",
    template: (name: string) => `¿Se puede usar ${name} en el embarazo?`,
  },
  {
    label: "Interacciones",
    template: (name: string) => `¿Qué interacciones importantes tiene ${name}?`,
  },
] as const;

export function ChatComposer({ className, voice }: ComponentProps<"div"> & { voice: VoiceStatus | null }) {
  const {
    input,
    isLoading,
    language,
    readingLevel,
    setInput,
    setLanguage,
    setReadingLevel,
    status,
    submitQuestion,
    stop,
  } = useWorkspace();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const isMobile = useIsMobile();
  const recording = useVoiceRecording(voice?.max_recording_seconds ?? 20, (transcript) => {
    setInput((draft) => [draft.trimEnd(), transcript].filter(Boolean).join(" "));
  });
  const voiceBusy = recording.state !== "idle";
  const isRecording = recording.state === "recording";

  const [photoBusy, setPhotoBusy] = useState(false);
  const [rematchBusy, setRematchBusy] = useState(false);
  const [photoError, setPhotoError] = useState<string | null>(null);
  const [photoResult, setPhotoResult] = useState<PhotoIdentifyResponse | null>(null);
  const [confirmedProduct, setConfirmedProduct] = useState<PackageCandidateMatch | null>(null);

  // Editable transcription fields so the user can correct glare/blur before matching.
  const [editIngredient, setEditIngredient] = useState("");
  const [editStrength, setEditStrength] = useState("");
  const [editFormulation, setEditFormulation] = useState("");
  const [editRegistration, setEditRegistration] = useState("");

  function openPhotoPicker() {
    fileInputRef.current?.click();
  }

  function clearPhotoFlow() {
    setPhotoResult(null);
    setConfirmedProduct(null);
    setPhotoError(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  }

  async function handlePhotoSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setPhotoBusy(true);
    setPhotoError(null);
    setConfirmedProduct(null);

    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch("/api/v1/medicine-photo/identify", {
        method: "POST",
        body: formData,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || `No se pudo analizar la foto (${res.status}).`);
      }
      const parsed = photoIdentifyResponseSchema.parse(await res.json());
      setPhotoResult(parsed);
      setEditIngredient(parsed.extracted.active_ingredient);
      setEditStrength(parsed.extracted.strength);
      setEditFormulation(parsed.extracted.formulation);
      setEditRegistration(parsed.extracted.registration_number);
    } catch (err) {
      setPhotoError(err instanceof Error ? err.message : "Error analizando la foto.");
    } finally {
      setPhotoBusy(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    }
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
          active_ingredient: editIngredient.trim(),
          strength: editStrength.trim(),
          formulation: editFormulation.trim(),
          registration_number: editRegistration.trim(),
          quality_issues: [],
          confidence: "high",
        }),
      });
      if (!res.ok) {
        throw new Error(`No se pudo re-buscar el producto (${res.status}).`);
      }
      const parsed = photoIdentifyResponseSchema.parse(await res.json());
      setPhotoResult(parsed);
    } catch (err) {
      setPhotoError(err instanceof Error ? err.message : "Error re-buscando en DIGEMID.");
    } finally {
      setRematchBusy(false);
    }
  }

  function handleSend(rawText: string) {
    const trimmed = rawText.trim();
    if (!trimmed || voiceBusy) return;
    if (confirmedProduct) {
      const lower = trimmed.toLowerCase();
      const prodLower = confirmedProduct.display_name.toLowerCase();
      const ingLower = confirmedProduct.active_ingredient.toLowerCase();
      const alreadyNamed =
        lower.includes(prodLower) || (ingLower.length >= 4 && lower.includes(ingLower));
      const finalPrompt = alreadyNamed
        ? trimmed
        : `${trimmed} (${confirmedProduct.display_name})`;
      submitQuestion(finalPrompt);
      setConfirmedProduct(null);
      setPhotoResult(null);
      return;
    }
    submitQuestion(trimmed);
  }

  function handleQuickAsk(question: string) {
    submitQuestion(question);
    setConfirmedProduct(null);
    setPhotoResult(null);
  }

  return (
    <div
      className={cn(
        "relative z-20 shrink-0 border-t border-border bg-card/60 px-4 pt-4 pb-[calc(0.85rem+env(safe-area-inset-bottom))] md:px-8 md:pb-4",
        className,
      )}
    >
      <input
        accept="image/jpeg,image/png,image/webp"
        capture="environment"
        className="hidden"
        onChange={handlePhotoSelected}
        ref={fileInputRef}
        type="file"
      />
      <div className="mx-auto w-full max-w-4xl space-y-3">
        {photoBusy ? (
          <div className="flex items-center gap-2.5 rounded-xl border border-border bg-card px-4 py-3 text-xs text-muted-foreground shadow-sm">
            <Loader2Icon className="size-4 animate-spin text-foreground" aria-hidden="true" />
            <span>
              Analizando foto del empaque con visión multimodal (metadatos EXIF eliminados, la foto no se guarda)...
            </span>
          </div>
        ) : null}

        {photoError ? (
          <div
            className="flex items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-700 dark:text-rose-300"
            role="alert"
          >
            <span>{photoError}</span>
            <button
              aria-label="Descartar error de la foto"
              className="flex size-8 shrink-0 items-center justify-center rounded-md hover:bg-rose-500/15 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rose-600"
              onClick={() => setPhotoError(null)}
              type="button"
            >
              <XIcon className="size-4" aria-hidden="true" />
            </button>
          </div>
        ) : null}

        {photoResult && !confirmedProduct ? (
          <div className="space-y-3 rounded-2xl border border-border bg-card p-4 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold uppercase tracking-[0.14em] text-foreground">
                    Identificación por foto · Confirma la presentación
                  </span>
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {formatDurationMs(photoResult.elapsed_ms)} · {formatCostUsd(photoResult.estimated_cost_usd)}
                  </span>
                </div>
                <p className="text-xs text-muted-foreground">{photoResult.guidance}</p>
              </div>
              <div className="flex items-center gap-1.5">
                <Button onClick={openPhotoPicker} size="xs" type="button" variant="outline">
                  <CameraIcon className="mr-1 size-3.5" aria-hidden="true" />
                  Otra foto
                </Button>
                <button
                  aria-label="Cerrar identificación por foto"
                  className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                  onClick={clearPhotoFlow}
                  type="button"
                >
                  <XIcon className="size-4" aria-hidden="true" />
                </button>
              </div>
            </div>

            {photoResult.extracted.quality_issues.length > 0 ? (
              <div className="flex flex-wrap items-center gap-1.5">
                {photoResult.extracted.quality_issues.map((issue) => (
                  <span
                    className="inline-flex items-center gap-1 rounded-md border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:text-amber-200"
                    key={issue}
                  >
                    <AlertTriangleIcon className="size-3" aria-hidden="true" />
                    {QUALITY_ISSUE_LABELS[issue] ?? issue}
                  </span>
                ))}
              </div>
            ) : null}

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
              <input
                aria-label="Principio activo leído"
                className="h-8 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                onChange={(e) => setEditIngredient(e.target.value)}
                placeholder="Principio activo"
                value={editIngredient}
              />
              <input
                aria-label="Concentración leída"
                className="h-8 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                onChange={(e) => setEditStrength(e.target.value)}
                placeholder="Concentración (ej. 500 mg)"
                value={editStrength}
              />
              <input
                aria-label="Forma farmacéutica leída"
                className="h-8 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                onChange={(e) => setEditFormulation(e.target.value)}
                placeholder="Forma (tableta, gel...)"
                value={editFormulation}
              />
              <input
                aria-label="Registro sanitario leído"
                className="h-8 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                onChange={(e) => setEditRegistration(e.target.value)}
                placeholder="Reg. San. (opcional)"
                value={editRegistration}
              />
              <Button
                className="h-8"
                disabled={rematchBusy}
                onClick={handleRematch}
                size="xs"
                type="button"
                variant="outline"
              >
                {rematchBusy ? (
                  <Loader2Icon className="mr-1 size-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <RefreshCwIcon className="mr-1 size-3.5" aria-hidden="true" />
                )}
                Re-buscar
              </Button>
            </div>

            {photoResult.candidates.length > 0 ? (
              <div className="space-y-1.5">
                <p className="text-[11px] font-medium text-muted-foreground">
                  Selecciona la presentación oficial DIGEMID para consultar su inserto:
                </p>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {photoResult.candidates.map((cand) => (
                    <button
                      className="flex flex-col justify-between rounded-xl border border-border bg-background/80 p-3 text-left transition-colors hover:border-foreground/50 hover:bg-muted/40"
                      key={cand.document_id}
                      onClick={() => setConfirmedProduct(cand)}
                      type="button"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-1.5">
                          <span className="text-xs font-semibold text-foreground">
                            {cand.display_name}
                          </span>
                          {cand.has_reviewed_card ? (
                            <ShieldCheckIcon
                              className="size-3.5 shrink-0 text-emerald-600 dark:text-emerald-400"
                              aria-label="Ficha verificada"
                            />
                          ) : null}
                        </div>
                        <p className="mt-0.5 truncate font-mono text-[10px] text-muted-foreground">
                          {cand.filename}
                        </p>
                      </div>
                      <span className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-sky-700 dark:text-sky-300">
                        <CheckCircle2Icon className="size-3.5" aria-hidden="true" />
                        Confirmar presentación
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-800 dark:text-amber-200">
                No se encontró una presentación coincidente en el catálogo oficial OTC publicado de DIGEMID. Puedes corregir los campos arriba y pulsar <strong>Re-buscar</strong> o tomar otra foto.
              </div>
            )}

            <p className="text-[10.5px] text-muted-foreground">
              Privacidad: metadatos EXIF/GPS eliminados antes del análisis · la foto no se almacena en el servidor · las respuestas se fundamentan únicamente en el PDF oficial DIGEMID.
            </p>
          </div>
        ) : null}

        {confirmedProduct ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-3.5 py-2.5 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1 font-semibold text-emerald-800 dark:text-emerald-200">
                <CheckCircle2Icon className="size-4" aria-hidden="true" />
                Confirmado: {confirmedProduct.display_name}
              </span>
              <div className="flex flex-wrap gap-1.5">
                {QUICK_PHOTO_QUESTIONS.map((item) => (
                  <button
                    className="rounded-md border border-emerald-500/35 bg-background/80 px-2 py-0.5 text-[11px] font-medium text-foreground transition-colors hover:bg-background"
                    disabled={isLoading}
                    key={item.label}
                    onClick={() => handleQuickAsk(item.template(confirmedProduct.display_name))}
                    type="button"
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
            <button
              aria-label="Cambiar presentación confirmada"
              className="rounded-md p-1 text-emerald-800 hover:bg-emerald-500/20 dark:text-emerald-200"
              onClick={clearPhotoFlow}
              type="button"
            >
              <XIcon className="size-3.5" aria-hidden="true" />
            </button>
          </div>
        ) : null}

        <div className="w-full">
          <PromptInput
            className="relative border border-border bg-popover shadow-[0_14px_38px_-28px_rgba(19,36,51,0.38)] transition-[box-shadow,border-color] duration-200 ease-out focus-within:border-brand-accent/60 focus-within:ring-brand-accent/20"
            onSubmit={(message, event) => {
              event.preventDefault();
              handleSend(message.text);
            }}
          >
            <PromptInputTextarea
              className={cn(
                "min-h-15 resize-none bg-transparent px-5 py-[1.15rem] text-sm leading-6 text-foreground shadow-none placeholder:text-muted-foreground/80 focus-visible:ring-0",
                voice?.enabled ? "pr-40" : "pr-28",
              )}
              disabled={isLoading}
              onChange={(event) => setInput(event.target.value)}
              placeholder={
                confirmedProduct
                  ? `Pregunta sobre ${confirmedProduct.display_name}...`
                  : isMobile
                    ? "Pregunte o compare medicamentos..."
                    : "Pregunte sobre normativa, registros, compare medicamentos o suba una foto de la caja..."
              }
              rows={1}
              value={input}
            />
            <button
              aria-label="Identificar medicamento con foto de la caja"
              className="absolute right-14 bottom-2.5 flex size-10 items-center justify-center rounded-lg border border-border bg-background/80 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50"
              disabled={isLoading || photoBusy}
              onClick={openPhotoPicker}
              title="Subir o tomar foto de la caja del medicamento"
              type="button"
            >
              <CameraIcon className="size-4.5" aria-hidden="true" />
            </button>
            {voice?.enabled ? (
              <button
                aria-label={isRecording ? "Detener grabación y transcribir" : "Grabar consulta en español"}
                aria-pressed={isRecording}
                className={cn(
                  "absolute right-[6.375rem] bottom-2.5 flex size-10 items-center justify-center rounded-lg border border-border bg-background/80 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50",
                  isRecording && "border-destructive text-destructive",
                )}
                disabled={isLoading || (voiceBusy && !isRecording)}
                onClick={isRecording ? recording.finish : recording.start}
                title={isRecording ? "Detener grabación y transcribir" : "Grabar consulta en español"}
                type="button"
              >
                {isRecording ? <SquareIcon className="size-4" aria-hidden="true" /> : <MicIcon className="size-4.5" aria-hidden="true" />}
              </button>
            ) : null}
            <PromptInputSubmit
              aria-label={isLoading ? "Detener respuesta" : "Enviar consulta"}
              className="absolute right-2.5 bottom-2.5 size-10 rounded-lg bg-brand-accent text-brand-accent-foreground shadow-sm transition-[background-color,transform] duration-150 ease-out hover:scale-[1.02] hover:bg-brand-accent/90 active:scale-[0.97]"
              disabled={!isLoading && (!input.trim() || voiceBusy)}
              onStop={stop}
              status={status}
            />
          </PromptInput>
          {voiceBusy || recording.message || voice?.enabled === false ? (
            <div className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
              <span role="status">
                {recording.state === "permission" && "Esperando permiso del micrófono…"}
                {isRecording && "Grabando en español"}
                {recording.state === "transcribing" && "Transcribiendo grabación…"}
                {!voiceBusy && (recording.message || "Voz no disponible. Puedes escribir tu consulta.")}
              </span>
              {isRecording && (
                <span className="font-mono tabular-nums" role="timer">
                  0:{String(recording.seconds).padStart(2, "0")} / 0:{voice?.max_recording_seconds}
                </span>
              )}
              {voiceBusy && (
                <Button onClick={recording.cancel} size="xs" type="button" variant="outline">
                  Cancelar grabación
                </Button>
              )}
            </div>
          ) : null}
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <div className="flex flex-wrap items-center gap-2">
              <div
                aria-label="Idioma de respuesta"
                className="inline-flex rounded-lg border border-border bg-card p-0.5"
                role="group"
              >
                <button
                  className={cn(
                    "rounded-md px-2 py-0.5 text-[11px] font-medium transition-colors",
                    language === "es"
                      ? "bg-foreground text-background"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                  aria-pressed={language === "es"}
                  disabled={isLoading}
                  onClick={() => setLanguage("es")}
                  type="button"
                >
                  Español
                </button>
                <button
                  className={cn(
                    "rounded-md px-2 py-0.5 text-[11px] font-medium transition-colors",
                    language === "quz"
                      ? "bg-foreground text-background"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                  aria-pressed={language === "quz"}
                  disabled={isLoading}
                  onClick={() => setLanguage("quz")}
                  title="Quechua Sureño (Cusco-Collao) con referencia clínica en español"
                  type="button"
                >
                  Quechua Sureño
                </button>
              </div>
              {language === "es" ? (
                <button
                  aria-pressed={readingLevel === "plain"}
                  className={cn(
                    "rounded-lg border px-2 py-0.5 text-[11px] font-medium transition-colors",
                    readingLevel === "plain"
                      ? "border-teal-500/40 bg-teal-500/15 text-teal-800 dark:text-teal-200"
                      : "border-border bg-card text-muted-foreground hover:text-foreground",
                  )}
                  disabled={isLoading}
                  onClick={() =>
                    setReadingLevel(readingLevel === "plain" ? "standard" : "plain")
                  }
                  title="Explicar en lenguaje sencillo conservando dosis exactas y advertencias"
                  type="button"
                >
                  {readingLevel === "plain" ? "✓ Lenguaje sencillo" : "Lenguaje sencillo"}
                </button>
              ) : (
                <span className="text-[10.5px] text-muted-foreground">
                  Cusco-Collao · incluye referencia DIGEMID en español
                </span>
              )}
            </div>
            <span className="hidden sm:inline">
              Enter para enviar · Cámara para consultar con foto de la caja
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
