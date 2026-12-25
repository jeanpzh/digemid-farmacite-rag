"use client";

import { AlertTriangleIcon, CameraIcon, CheckCircle2Icon, Loader2Icon, MicIcon, RefreshCwIcon, ShieldCheckIcon, SquareIcon, XIcon } from "lucide-react";
import type { ComponentProps } from "react";

import { Button } from "@/components/ui/button";
import {
  PromptInput,
  PromptInputActions,
  PromptInputAttachButton,
  PromptInputButton,
  PromptInputHeader,
  PromptInputSubmit,
  PromptInputTextarea,
  PromptInputToolbar,
  PromptInputTools,
  usePromptInput,
} from "@/components/ui/chatcn/prompt-input";
import { useWorkspace, type ReadingLevel, type ResponseLanguage } from "@/components/workspace/workspace-provider";
import { useMedicinePhoto, type PhotoEdits } from "@/hooks/use-medicine-photo";
import { useChatcnShellMobile } from "@/hooks/use-chatcn-shell-media";
import { useVoiceRecording } from "@/hooks/use-voice-recording";
import { formatCostUsd, formatDurationMs } from "@/lib/turn-metrics";
import { cn } from "@/lib/utils";
import { QUALITY_ISSUE_LABELS, type PackageCandidateMatch, type PhotoIdentifyResponse } from "@/lib/validation/medicine-photo";
import type { VoiceStatus } from "@/lib/voice-audio";

const QUICK_PHOTO_QUESTIONS = [
  { label: "Dosis máxima diaria", template: (n: string) => `¿Cuál es la dosis máxima diaria de ${n} en adultos?` },
  { label: "Contraindicaciones", template: (n: string) => `¿Cuáles son las contraindicaciones de ${n}?` },
  { label: "Embarazo", template: (n: string) => `¿Se puede usar ${n} en el embarazo?` },
  { label: "Interacciones", template: (n: string) => `¿Qué interacciones importantes tiene ${n}?` },
] as const;

const PHOTO_ACCEPT = "image/jpeg,image/png,image/webp";
const MAX_PHOTO_BYTES = 6 * 1024 * 1024;
const INPUT_CLS = "h-8 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring";

function buildScopedQuestion(rawText: string, confirmedProduct: PackageCandidateMatch | null): string {
  const trimmed = rawText.trim();
  if (!confirmedProduct) return trimmed;
  const lower = trimmed.toLowerCase();
  const ingLower = confirmedProduct.active_ingredient.toLowerCase();
  const alreadyNamed = lower.includes(confirmedProduct.display_name.toLowerCase()) || (ingLower.length >= 4 && lower.includes(ingLower));
  return alreadyNamed ? trimmed : `${trimmed} (${confirmedProduct.display_name})`;
}

function PhotoIdentificationCard({
  edits,
  pickerDisabled,
  onClear,
  onConfirm,
  onEditChange,
  onOpenPicker,
  onRematch,
  photoResult,
  rematchBusy,
}: {
  edits: PhotoEdits;
  pickerDisabled: boolean;
  onClear: () => void;
  onConfirm: (candidate: PackageCandidateMatch) => void;
  onEditChange: (patch: Partial<PhotoEdits>) => void;
  onOpenPicker: () => void;
  onRematch: () => void;
  photoResult: PhotoIdentifyResponse;
  rematchBusy: boolean;
}) {
  return (
    <div className="space-y-3 rounded-2xl border border-border bg-card p-4 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-[0.14em] text-foreground">Identificación por foto · Confirma la presentación</span>
            <span className="font-mono text-[11px] text-muted-foreground">{formatDurationMs(photoResult.elapsed_ms)} · {formatCostUsd(photoResult.estimated_cost_usd)}</span>
          </div>
          <p className="text-xs text-muted-foreground">{photoResult.guidance}</p>
        </div>
        <div className="flex items-center gap-1.5">
          <Button disabled={pickerDisabled} onClick={onOpenPicker} size="xs" type="button" variant="outline"><CameraIcon className="mr-1 size-3.5" aria-hidden="true" />Otra foto</Button>
          <button aria-label="Cerrar identificación por foto" className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground" onClick={onClear} type="button"><XIcon className="size-4" aria-hidden="true" /></button>
        </div>
      </div>
      {photoResult.extracted.quality_issues.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1.5">
          {photoResult.extracted.quality_issues.map((issue) => (
            <span className="inline-flex items-center gap-1 rounded-md border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:text-amber-200" key={issue}>
              <AlertTriangleIcon className="size-3" aria-hidden="true" />{QUALITY_ISSUE_LABELS[issue] ?? issue}
            </span>
          ))}
        </div>
      ) : null}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        <input aria-label="Principio activo leído" className={INPUT_CLS} onChange={(e) => onEditChange({ ingredient: e.target.value })} placeholder="Principio activo" value={edits.ingredient} />
        <input aria-label="Concentración leída" className={INPUT_CLS} onChange={(e) => onEditChange({ strength: e.target.value })} placeholder="Concentración (ej. 500 mg)" value={edits.strength} />
        <input aria-label="Forma farmacéutica leída" className={INPUT_CLS} onChange={(e) => onEditChange({ formulation: e.target.value })} placeholder="Forma (tableta, gel...)" value={edits.formulation} />
        <input aria-label="Registro sanitario leído" className={INPUT_CLS} onChange={(e) => onEditChange({ registration: e.target.value })} placeholder="Reg. San. (opcional)" value={edits.registration} />
        <Button className="h-8" disabled={rematchBusy} onClick={onRematch} size="xs" type="button" variant="outline">
          {rematchBusy ? <Loader2Icon className="mr-1 size-3.5 animate-spin" aria-hidden="true" /> : <RefreshCwIcon className="mr-1 size-3.5" aria-hidden="true" />}Re-buscar
        </Button>
      </div>
      {photoResult.candidates.length > 0 ? (
        <div className="space-y-1.5">
          <p className="text-[11px] font-medium text-muted-foreground">Selecciona la presentación oficial DIGEMID para consultar su inserto:</p>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            {photoResult.candidates.map((cand) => (
              <button className="flex flex-col justify-between rounded-xl border border-border bg-background/80 p-3 text-left transition-colors hover:border-foreground/50 hover:bg-muted/40" key={cand.document_id} onClick={() => onConfirm(cand)} type="button">
                <div>
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="text-xs font-semibold text-foreground">{cand.display_name}</span>
                    {cand.has_reviewed_card ? <ShieldCheckIcon className="size-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" aria-label="Ficha verificada" /> : null}
                  </div>
                  <p className="mt-0.5 truncate font-mono text-[10px] text-muted-foreground">{cand.filename}</p>
                </div>
                <span className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-sky-700 dark:text-sky-300"><CheckCircle2Icon className="size-3.5" aria-hidden="true" />Confirmar presentación</span>
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-800 dark:text-amber-200">
          No se encontró una presentación coincidente en el catálogo oficial OTC publicado de DIGEMID. Puedes corregir los campos arriba y pulsar <strong>Re-buscar</strong> o tomar otra foto.
        </div>
      )}
      <p className="text-[10.5px] text-muted-foreground">Privacidad: metadatos EXIF/GPS eliminados antes del análisis · la foto no se almacena en el servidor · las respuestas se fundamentan únicamente en el PDF oficial DIGEMID.</p>
    </div>
  );
}

function PhotoStatusBanners({
  submitDisabled,
  onQuickQuestion,
  photo,
}: {
  submitDisabled: boolean;
  onQuickQuestion: (question: string) => void;
  photo: ReturnType<typeof useMedicinePhoto>;
}) {
  const { openFilePicker, filesDisabled } = usePromptInput();

  return (
    <div className="w-full space-y-2.5">
      {photo.photoBusy ? (
        <div className="flex items-center gap-2.5 rounded-xl border border-border bg-card px-4 py-3 text-xs text-muted-foreground shadow-sm">
          <Loader2Icon className="size-4 animate-spin text-foreground" aria-hidden="true" />
          <span>Analizando foto del empaque con visión multimodal (metadatos EXIF eliminados, la foto no se guarda)...</span>
        </div>
      ) : null}

      {photo.photoError ? (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-700 dark:text-rose-300" role="alert">
          <span>{photo.photoError}</span>
          <button aria-label="Descartar error de la foto" className="flex size-8 shrink-0 items-center justify-center rounded-md hover:bg-rose-500/15 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rose-600" onClick={() => photo.setPhotoError(null)} type="button">
            <XIcon className="size-4" aria-hidden="true" />
          </button>
        </div>
      ) : null}

      {photo.photoResult && !photo.confirmedProduct ? (
        <PhotoIdentificationCard
          edits={photo.edits}
          onClear={photo.clearPhotoFlow}
          onConfirm={photo.setConfirmedProduct}
          onEditChange={photo.updateEdits}
          onOpenPicker={openFilePicker}
          pickerDisabled={filesDisabled}
          onRematch={() => void photo.handleRematch()}
          photoResult={photo.photoResult}
          rematchBusy={photo.rematchBusy}
        />
      ) : null}

      {photo.confirmedProduct ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-3.5 py-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 font-semibold text-emerald-800 dark:text-emerald-200"><CheckCircle2Icon className="size-4" aria-hidden="true" />Confirmado: {photo.confirmedProduct.display_name}</span>
            <div className="flex flex-wrap gap-1.5">
              {QUICK_PHOTO_QUESTIONS.map((item) => (
                <button className="rounded-md border border-emerald-500/35 bg-background/80 px-2 py-0.5 text-[11px] font-medium text-foreground hover:bg-background" disabled={submitDisabled} key={item.label} onClick={() => onQuickQuestion(item.template(photo.confirmedProduct!.display_name))} type="button">
                  {item.label}
                </button>
              ))}
            </div>
          </div>
          <button aria-label="Cambiar presentación confirmada" className="rounded-md p-1 text-emerald-800 hover:bg-emerald-500/20 dark:text-emerald-200" onClick={photo.clearPhotoFlow} type="button"><XIcon className="size-3.5" aria-hidden="true" /></button>
        </div>
      ) : null}
    </div>
  );
}

function ComposerMetaRow({
  isLoading,
  language,
  onLanguageChange,
  onReadingLevelChange,
  readingLevel,
  recording,
  voice,
}: {
  isLoading: boolean;
  language: ResponseLanguage;
  onLanguageChange: (language: ResponseLanguage) => void;
  onReadingLevelChange: (level: ReadingLevel) => void;
  readingLevel: ReadingLevel;
  recording: ReturnType<typeof useVoiceRecording>;
  voice: VoiceStatus | null;
}) {
  const voiceBusy = recording.state !== "idle";
  const isRecording = recording.state === "recording";

  return (
    <>
      {voiceBusy || recording.message || voice?.enabled === false ? (
        <div className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
          <span role="status">
            {recording.state === "permission" && "Esperando permiso del micrófono…"}
            {isRecording && "Grabando en español"}
            {recording.state === "transcribing" && "Transcribiendo grabación…"}
            {!voiceBusy && (recording.message || "Voz no disponible. Puedes escribir tu consulta.")}
          </span>
          {isRecording && <span className="font-mono tabular-nums" role="timer">0:{String(recording.seconds).padStart(2, "0")} / 0:{voice?.max_recording_seconds}</span>}
          {voiceBusy && <Button onClick={recording.cancel} size="xs" type="button" variant="outline">Cancelar grabación</Button>}
        </div>
      ) : null}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
        <div className="flex flex-wrap items-center gap-2">
          <div aria-label="Idioma de respuesta" className="inline-flex rounded-lg border border-border bg-card p-0.5" role="group">
            {([["es", "Español", undefined], ["quz", "Quechua Sureño", "Quechua Sureño (Cusco-Collao) con referencia clínica en español"]] as const).map(([code, label, title]) => (
              <button aria-pressed={language === code} className={cn("rounded-md px-2 py-0.5 text-[11px] font-medium transition-colors", language === code ? "bg-foreground text-background" : "text-muted-foreground hover:text-foreground")} disabled={isLoading} key={code} onClick={() => onLanguageChange(code)} title={title} type="button">
                {label}
              </button>
            ))}
          </div>
          {language === "es" ? (
            <button aria-pressed={readingLevel === "plain"} className={cn("rounded-lg border px-2 py-0.5 text-[11px] font-medium transition-colors", readingLevel === "plain" ? "border-teal-500/40 bg-teal-500/15 text-teal-800 dark:text-teal-200" : "border-border bg-card text-muted-foreground hover:text-foreground")} disabled={isLoading} onClick={() => onReadingLevelChange(readingLevel === "plain" ? "standard" : "plain")} title="Explicar en lenguaje sencillo conservando dosis exactas y advertencias" type="button">
              {readingLevel === "plain" ? "✓ Lenguaje sencillo" : "Lenguaje sencillo"}
            </button>
          ) : <span className="text-[10.5px] text-muted-foreground">Cusco-Collao · incluye referencia DIGEMID en español</span>}
        </div>
        <span className="hidden sm:inline pointer-coarse:hidden">Enter para enviar · Mayús + Enter para una nueva línea</span>
      </div>
    </>
  );
}

function VoiceRecordButton({
  isLoading,
  recording,
}: {
  isLoading: boolean;
  recording: ReturnType<typeof useVoiceRecording>;
}) {
  const voiceBusy = recording.state !== "idle";
  const isRecording = recording.state === "recording";
  const label = isRecording ? "Detener grabación y transcribir" : "Grabar consulta en español";

  return (
    <PromptInputButton
      aria-pressed={isRecording}
      className={cn("size-9", isRecording && "text-destructive hover:text-destructive")}
      disabled={isLoading || (voiceBusy && !isRecording)}
      onClick={isRecording ? recording.finish : recording.start}
      tooltip={label}
    >
      {isRecording ? <SquareIcon aria-hidden="true" /> : <MicIcon aria-hidden="true" />}
    </PromptInputButton>
  );
}

export function ChatComposer({
  className,
  variant = "docked",
  voice,
}: ComponentProps<"div"> & { variant?: "docked" | "inline"; voice: VoiceStatus | null }) {
  const { input, isLoading, language, readingLevel, setInput, setLanguage, setReadingLevel, status, submitQuestion, stop } = useWorkspace();
  const isMobile = useChatcnShellMobile();
  const photo = useMedicinePhoto();
  const recording = useVoiceRecording(voice?.max_recording_seconds ?? 20, (t) => setInput((d) => [d.trimEnd(), t].filter(Boolean).join(" ")));
  const voiceBusy = recording.state !== "idle";

  function handleSend(rawText: string) {
    const question = buildScopedQuestion(rawText, photo.confirmedProduct);
    if (!question || voiceBusy) return;
    submitQuestion(question);
    if (photo.confirmedProduct) photo.clearPhotoFlow();
  }

  const isInline = variant === "inline";
  const placeholder = photo.confirmedProduct
    ? `Pregunta sobre ${photo.confirmedProduct.display_name}...`
    : isMobile
      ? "Pregunte o compare medicamentos..."
      : "Pregunte sobre normativa, registros, compare medicamentos o suba una foto de la caja...";

  return (
    <div
      className={cn(
        "relative z-20 shrink-0",
        isInline
          ? "w-full"
          : "border-t border-border/70 bg-background/85 px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] backdrop-blur-sm md:px-6 md:pb-3.5",
        className,
      )}
    >
      <div className={cn("w-full", !isInline && "mx-auto max-w-3xl")}>
        <PromptInput
          accept={PHOTO_ACCEPT}
          cancelWhileSubmitting
          capture="environment"
          dropHint="JPG, PNG o WebP · máx. 6 MB"
          dropLabel="Suelta una foto del empaque"
          dropRejectLabel="Suelta una sola imagen JPG, PNG o WebP"
          filesDisabled={isLoading || photo.photoBusy || photo.rematchBusy}
          maxFiles={1}
          maxFileSize={MAX_PHOTO_BYTES}
          onFiles={([file]) => { if (file) void photo.identifyPhoto(file); }}
          onFilesRejected={photo.handlePhotoReject}
          onStop={stop}
          onSubmit={({ text }) => handleSend(text)}
          onValueChange={setInput}
          status={status === "submitted" ? "submitting" : status === "streaming" ? "streaming" : "idle"}
          streamingAnnouncement="Generando respuesta. Pulsa Escape para detenerla."
          value={input}
        >
          <PromptInputHeader>
            {photo.photoBusy || photo.photoError || photo.photoResult ? (
              <PhotoStatusBanners
                onQuickQuestion={handleSend}
                photo={photo}
                submitDisabled={isLoading || voiceBusy}
              />
            ) : null}
          </PromptInputHeader>
          <PromptInputTextarea aria-label="Consulta" placeholder={placeholder} readOnly={isLoading} />
          <PromptInputToolbar>
            <PromptInputTools>
              <PromptInputAttachButton
                className="size-9"
                tooltip="Subir o tomar foto de la caja del medicamento"
              >
                <CameraIcon aria-hidden="true" />
              </PromptInputAttachButton>
            </PromptInputTools>
            <PromptInputActions>
              {voice?.enabled ? <VoiceRecordButton isLoading={isLoading} recording={recording} /> : null}
              <PromptInputSubmit
                className="bg-brand-accent text-brand-accent-foreground hover:bg-brand-accent/90"
                disabled={!isLoading && voiceBusy}
                labels={{ send: "Enviar consulta", stop: "Detener respuesta", submitting: "Enviando consulta" }}
                size="lg"
              />
            </PromptInputActions>
          </PromptInputToolbar>
        </PromptInput>
        <ComposerMetaRow
          isLoading={isLoading}
          language={language}
          onLanguageChange={setLanguage}
          onReadingLevelChange={setReadingLevel}
          readingLevel={readingLevel}
          recording={recording}
          voice={voice}
        />
      </div>
    </div>
  );
}
