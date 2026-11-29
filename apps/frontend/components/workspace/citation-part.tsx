"use client";

import { cn } from "@/lib/utils";
import type { Citation } from "@/lib/validation/rag-stream";

export type CitationFlag = {
  /** Short Spanish verdict label, e.g. "Sin soporte en la página citada". */
  label: string;
  reason: string;
};

export function CitationPart({
  active,
  citation,
  flag,
  onClick,
}: {
  active: boolean;
  citation: Citation;
  flag?: CitationFlag;
  onClick: () => void;
}) {
  const label = citation.label.replace(/^S/, "");
  const page = citation.location.pageLabel ?? citation.location.page;
  const description = `Abrir fuente ${label}: ${citation.source.filename}, página ${page}`;

  return (
    <button
      aria-controls="sources-panel"
      aria-expanded={active}
      aria-label={flag ? `${description}. Revisar: ${flag.label}` : description}
      className={cn(
        "mx-1 inline-flex min-h-6 min-w-6 translate-y-[-1px] items-center justify-center gap-0.5 rounded border px-1.5 align-baseline text-xs font-semibold leading-none transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-secondary-foreground",
        flag
          ? active
            ? "border-amber-700 bg-amber-700 text-white dark:border-amber-300 dark:bg-amber-300 dark:text-amber-950"
            : "border-dashed border-amber-600 bg-amber-500/15 text-amber-800 hover:bg-amber-500/25 dark:border-amber-400 dark:text-amber-200"
          : active
            ? "border-secondary-foreground bg-secondary-foreground text-background"
            : "border-secondary-foreground/60 bg-secondary-foreground/8 text-secondary-foreground hover:bg-secondary-foreground/18",
      )}
      data-citation-id={citation.id}
      data-flagged={flag ? "true" : undefined}
      onClick={onClick}
      title={flag ? `${flag.label}: ${flag.reason}` : `${citation.source.filename} · pág. ${page}`}
      type="button"
    >
      [{label}]
      {flag ? (
        <span aria-hidden="true" className="text-[10px] leading-none">
          !
        </span>
      ) : null}
    </button>
  );
}
