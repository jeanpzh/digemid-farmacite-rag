"use client";

import {
  AlertTriangleIcon,
  FileTextIcon,
  HelpCircleIcon,
  ScaleIcon,
  ShieldCheckIcon,
} from "lucide-react";

import { cn } from "@/lib/utils";
import type {
  Citation,
  ComparedProduct,
  ComparisonCell,
  ComparisonReady,
} from "@/lib/validation/rag-stream";

const SOURCE_MODE_LABELS: Record<ComparedProduct["source_mode"], string> = {
  medicine_card: "Ficha verificada",
  retrieval: "Inserto DIGEMID",
  ambiguous: "Presentación ambigua",
  unresolved: "No disponible",
};

export function ComparisonTableCard({
  active = false,
  activeCitationId = null,
  citations,
  comparison,
  messageId = "compare",
  onCitationClick,
}: {
  active?: boolean;
  activeCitationId?: string | null;
  citations: Citation[];
  comparison: ComparisonReady;
  messageId?: string;
  onCitationClick?: (
    citation: Citation,
    citations: Citation[],
    messageId: string,
  ) => void;
}) {
  const citationsByLabel = new Map(citations.map((c) => [c.label, c]));

  return (
    <div className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/35 px-4 py-3">
        <div className="flex items-center gap-2">
          <ScaleIcon className="size-4 text-muted-foreground" aria-hidden="true" />
          <span className="text-xs font-semibold uppercase tracking-[0.14em] text-foreground">
            Comparación lado a lado · DIGEMID
          </span>
        </div>
        {comparison.population_focus && comparison.population_focus !== "general" ? (
          <span className="rounded-md border border-border bg-background px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
            Enfoque: {comparison.population_focus}
          </span>
        ) : null}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[540px] border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-border bg-background/60">
              <th className="w-40 px-4 py-3 align-top text-[11px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                Campo
              </th>
              <ProductHeaderCell product={comparison.left} />
              <ProductHeaderCell product={comparison.right} />
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {comparison.rows.map((row) => (
              <tr className="align-top transition-colors hover:bg-muted/20" key={row.field_key}>
                <th className="px-4 py-3 font-semibold text-foreground">
                  {row.label}
                </th>
                <DataCell
                  active={active}
                  activeCitationId={activeCitationId}
                  cell={row.left}
                  citations={citations}
                  citationsByLabel={citationsByLabel}
                  messageId={messageId}
                  onCitationClick={onCitationClick}
                />
                <DataCell
                  active={active}
                  activeCitationId={activeCitationId}
                  cell={row.right}
                  citations={citations}
                  citationsByLabel={citationsByLabel}
                  messageId={messageId}
                  onCitationClick={onCitationClick}
                />
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {comparison.disclaimer ? (
        <div className="border-t border-border bg-muted/25 px-4 py-2.5 text-[11px] leading-relaxed text-muted-foreground">
          {comparison.disclaimer}
        </div>
      ) : null}
    </div>
  );
}

function ProductHeaderCell({ product }: { product: ComparedProduct }) {
  const modeClass =
    product.source_mode === "medicine_card"
      ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
      : product.source_mode === "retrieval"
        ? "border-sky-500/35 bg-sky-500/10 text-sky-700 dark:text-sky-300"
        : product.source_mode === "ambiguous"
          ? "border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300"
          : "border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300";

  return (
    <th className="w-[40%] px-4 py-3 align-top">
      <div className="space-y-1">
        <p className="text-sm font-semibold text-foreground">{product.display_name}</p>
        <div className="flex flex-wrap items-center gap-1.5">
          <span className={cn("inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10px] font-medium", modeClass)}>
            {product.source_mode === "medicine_card" ? (
              <ShieldCheckIcon className="size-3" aria-hidden="true" />
            ) : null}
            {SOURCE_MODE_LABELS[product.source_mode]}
          </span>
          {product.filename ? (
            <span className="inline-flex items-center gap-1 font-mono text-[10px] font-normal text-muted-foreground">
              <FileTextIcon className="size-3" aria-hidden="true" />
              {product.filename}
            </span>
          ) : null}
        </div>
      </div>
    </th>
  );
}

function DataCell({
  active,
  activeCitationId,
  cell,
  citations,
  citationsByLabel,
  messageId,
  onCitationClick,
}: {
  active: boolean;
  activeCitationId: string | null;
  cell: ComparisonCell;
  citations: Citation[];
  citationsByLabel: Map<string, Citation>;
  messageId: string;
  onCitationClick?: (
    citation: Citation,
    citations: Citation[],
    messageId: string,
  ) => void;
}) {
  if (cell.status !== "cited") {
    const isWarning = cell.status === "conflicting" || cell.status === "ambiguous";
    return (
      <td className="px-4 py-3">
        <div
          className={cn(
            "flex items-start gap-1.5 rounded-lg border px-2.5 py-2 text-[11px] leading-relaxed",
            isWarning
              ? "border-amber-500/35 bg-amber-500/10 text-amber-800 dark:text-amber-200"
              : "border-dashed border-border bg-muted/40 text-muted-foreground",
          )}
        >
          {isWarning ? (
            <AlertTriangleIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
          ) : (
            <HelpCircleIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
          )}
          <span>{cell.reason || "No disponible en el inserto oficial."}</span>
        </div>
      </td>
    );
  }

  const citation = cell.citation_label ? citationsByLabel.get(cell.citation_label) : undefined;
  const isCitActive = Boolean(active && citation && activeCitationId === citation.id);

  return (
    <td className="px-4 py-3">
      <div className="space-y-1.5">
        <p className="text-[12.5px] leading-relaxed font-medium text-foreground">
          {cell.value}
        </p>
        {cell.qualifier ? (
          <p className="text-[11px] leading-relaxed text-muted-foreground">
            {cell.qualifier}
          </p>
        ) : null}
        {cell.citation_label ? (
          <div>
            {citation && onCitationClick ? (
              <button
                className={cn(
                  "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-[10.5px] font-semibold transition-colors",
                  isCitActive
                    ? "border-foreground bg-foreground text-background"
                    : "border-border bg-muted/60 text-foreground hover:border-foreground/50 hover:bg-muted",
                )}
                onClick={() => onCitationClick(citation, citations, messageId)}
                title={`${citation.source.filename} · pág. ${citation.location.page}`}
                type="button"
              >
                <span>[{cell.citation_label}]</span>
                {cell.source_page ? (
                  <span className="font-normal opacity-80">p.{cell.source_page}</span>
                ) : null}
              </button>
            ) : (
              <span className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/60 px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
                [{cell.citation_label}]
                {cell.source_page ? ` p.${cell.source_page}` : ""}
              </span>
            )}
          </div>
        ) : null}
      </div>
    </td>
  );
}
