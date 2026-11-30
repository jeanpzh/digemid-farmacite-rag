"use client";

import { ArrowLeftIcon, ArrowRightIcon, ExternalLinkIcon, XIcon } from "lucide-react";
import dynamic from "next/dynamic";
import { useEffect, useEffectEvent, useState } from "react";

import { useChatcnShellLayout } from "@/hooks/use-chatcn-shell-layout";
import { cn } from "@/lib/utils";
import type { Citation } from "@/lib/validation/rag-stream";
import { getCitationDocumentType } from "@/lib/workspace-view-model";

const PdfPreview = dynamic(
  () => import("@/components/query/pdf-preview").then((m) => m.PdfPreview),
  {
    ssr: false,
    loading: () => (
      <div className="flex aspect-[0.78] w-full items-center justify-center rounded-xl border border-border bg-muted/40 text-xs text-muted-foreground">
        Cargando PDF...
      </div>
    ),
  },
);

type SourcesPanelProps = {
  activeCitation: Citation | null;
  citations: Citation[];
  onClose: () => void;
  onSelect: (citation: Citation) => void;
};

const PASSAGE_CLAMP_CHARS = 420;

function CitedPassage({ citation }: { citation: Citation }) {
  const [expanded, setExpanded] = useState(false);
  const excerpt = citation.excerpt.trim();
  if (!excerpt) return null;
  const isLong = excerpt.length > PASSAGE_CLAMP_CHARS;
  const page = citation.location.pageLabel ?? citation.location.page;
  return (
    <figure className="rounded-xl border border-border border-l-4 border-l-secondary-foreground bg-card px-4 py-3">
      <figcaption className="text-[11px] font-semibold uppercase tracking-[0.16em] text-secondary-foreground">
        Pasaje citado · Página {page}
      </figcaption>
      <blockquote className={cn("mt-2 whitespace-pre-line font-editorial text-[0.98rem] leading-7 text-foreground", isLong && !expanded && "line-clamp-6")}>
        {excerpt}
      </blockquote>
      {isLong ? (
        <button aria-expanded={expanded} className="mt-2 rounded-md px-1 py-0.5 text-xs font-medium text-foreground underline underline-offset-4 hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent" onClick={() => setExpanded((v) => !v)} type="button">
          {expanded ? "Mostrar menos" : "Mostrar pasaje completo"}
        </button>
      ) : null}
    </figure>
  );
}

function CitationIndexRail({ activeCitation, citations, onSelect }: { activeCitation: Citation; citations: Citation[]; onSelect: (c: Citation) => void }) {
  return (
    <nav aria-label="Índice de evidencia" className="relative hidden min-h-0 flex-col items-center overflow-y-auto border-r border-border bg-card/55 px-2 py-5 md:flex">
      <div className="absolute top-8 bottom-8 left-1/2 w-px -translate-x-1/2 bg-brand-accent/35" aria-hidden="true" />
      <div className="relative flex flex-col gap-2.5">
        {citations.map((c) => {
          const selected = c.id === activeCitation.id;
          return (
            <button aria-current={selected ? "true" : undefined} aria-label={`Abrir evidencia ${c.label}`} className={cn("flex size-8 items-center justify-center rounded-full border bg-card text-[11px] font-semibold tabular-nums text-muted-foreground transition hover:scale-105 hover:border-brand-accent hover:bg-secondary hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent", selected && "border-brand-accent bg-brand-accent text-brand-accent-foreground shadow-sm")} key={c.id} onClick={() => onSelect(c)} type="button">
              {c.label.replace(/^S/, "")}
            </button>
          );
        })}
      </div>
    </nav>
  );
}

function SourceContent({
  activeCitation,
  citations,
  onClose,
  onSelect,
  showCloseButton,
}: SourcesPanelProps & { showCloseButton: boolean }) {
  const activeIndex = activeCitation ? citations.findIndex((c) => c.id === activeCitation.id) : -1;
  return (
    <div className="flex h-full min-h-0 w-full flex-1 flex-col overflow-hidden">
      <header className="flex shrink-0 items-start justify-between gap-4 border-b border-border bg-card/50 px-5 py-4">
        <div className="min-w-0">
          <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-secondary-foreground">
            Evidencia {String(activeIndex + 1).padStart(2, "0")} de {String(citations.length).padStart(2, "0")}
          </p>
          <h2 className="mt-1.5 truncate font-editorial text-xl font-semibold tracking-[-0.025em] text-foreground">
            {activeCitation?.source.filename ?? "Revisión de fuentes"}
          </h2>
          <p className="mt-1 text-xs text-muted-foreground">
            {activeCitation
              ? `${getCitationDocumentType(activeCitation.source.filename)} · Página ${activeCitation.location.pageLabel ?? activeCitation.location.page}${activeCitation.location.totalPages ? ` de ${activeCitation.location.totalPages}` : ""}`
              : "Compruebe el pasaje exacto detrás de la respuesta."}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {activeCitation?.source.url ? (
            <a aria-label="Abrir documento original" className="flex size-9 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent" href={`${activeCitation.source.url}#page=${activeCitation.location.page}`} rel="noopener noreferrer" target="_blank">
              <ExternalLinkIcon className="size-4" aria-hidden="true" />
            </a>
          ) : null}
          {showCloseButton ? (
            <button aria-label="Cerrar fuentes" className="flex size-9 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent" onClick={onClose} type="button">
              <XIcon className="size-4" aria-hidden="true" />
            </button>
          ) : null}
        </div>
      </header>
      <div className="min-h-0 w-full flex-1 overflow-y-auto">
        {activeCitation ? (
          <div className="space-y-5 px-4 py-4">
            <CitedPassage citation={activeCitation} key={`passage-${activeCitation.id}`} />
            <div className="rounded-2xl border border-border bg-card/65 p-2.5 shadow-[0_18px_50px_-38px_rgba(19,36,51,0.35)]">
              <PdfPreview citation={activeCitation} key={activeCitation.id} />
            </div>
            <section aria-label="Fuentes de esta respuesta" className="md:hidden">
              <div className="mb-3 flex items-center justify-between gap-3 px-1">
                <div>
                  <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">Navegar evidencia</p>
                  <p className="mt-0.5 text-xs text-muted-foreground">Seleccione otra cita para comparar.</p>
                </div>
                <div className="flex items-center gap-1.5">
                  {citations.length > 1 ? (
                    <>
                      <button aria-label="Evidencia anterior" className="flex size-7 items-center justify-center rounded-full border border-border bg-card disabled:opacity-40" disabled={activeIndex <= 0} onClick={() => onSelect(citations[activeIndex - 1])} type="button">
                        <ArrowLeftIcon className="size-3.5" aria-hidden="true" />
                      </button>
                      <span className="text-[11px] tabular-nums text-muted-foreground">{activeIndex + 1} / {citations.length}</span>
                      <button aria-label="Evidencia siguiente" className="flex size-7 items-center justify-center rounded-full border border-border bg-card disabled:opacity-40" disabled={activeIndex >= citations.length - 1} onClick={() => onSelect(citations[activeIndex + 1])} type="button">
                        <ArrowRightIcon className="size-3.5" aria-hidden="true" />
                      </button>
                    </>
                  ) : (
                    <span className="text-[11px] tabular-nums text-muted-foreground">{activeIndex + 1} / {citations.length}</span>
                  )}
                </div>
              </div>
              <div className="flex snap-x gap-2 overflow-x-auto pb-1">
                {citations.map((c) => {
                  const selected = c.id === activeCitation.id;
                  return (
                    <button aria-current={selected ? "true" : undefined} className={cn("group flex w-[78%] shrink-0 snap-start flex-col gap-2 rounded-xl border p-3 text-left transition sm:w-[62%]", "border-sidebar-border/70 bg-background/35 hover:border-brand-accent hover:bg-secondary", selected && "border-secondary-foreground/80 bg-secondary-foreground/8")} key={c.id} onClick={() => onSelect(c)} type="button">
                      <span className="flex items-center justify-between gap-2">
                        <span className={cn("flex size-7 items-center justify-center rounded-lg text-[11px] font-semibold", selected ? "bg-secondary-foreground text-background" : "bg-secondary-foreground/12 text-secondary-foreground")}>{c.label.replace(/^S/, "")}</span>
                        <ArrowRightIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                      </span>
                      <span className="min-w-0">
                        <span className="block truncate text-xs font-semibold text-foreground">{c.source.filename || `Fuente ${c.label}`}</span>
                        <span className="mt-1 block text-[11px] text-muted-foreground">Página {c.location.pageLabel ?? c.location.page}</span>
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          </div>
        ) : null}
      </div>
    </div>
  );
}

export function SourcesPanel({ activeCitation, citations, onClose, onSelect }: SourcesPanelProps) {
  const shell = useChatcnShellLayout();
  const open = activeCitation !== null;
  const handleClose = useEffectEvent(onClose);

  useEffect(() => {
    if (!open || shell?.mobile) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") handleClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, shell?.mobile]);

  if (!citations.length) return null;

  return (
    <div
      className="grid h-full min-h-0 w-full min-w-0 grid-cols-1 overflow-hidden bg-surface-subtle md:grid-cols-[3.25rem_minmax(0,1fr)]"
      id="sources-panel"
    >
      {activeCitation ? (
        <CitationIndexRail activeCitation={activeCitation} citations={citations} onSelect={onSelect} />
      ) : null}
      <SourceContent
        activeCitation={activeCitation}
        citations={citations}
        onClose={onClose}
        onSelect={onSelect}
        showCloseButton={!shell?.mobile}
      />
    </div>
  );
}
