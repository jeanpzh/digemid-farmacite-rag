"use client";

import {
  AlertTriangleIcon,
  FileTextIcon,
  HelpCircleIcon,
  ShieldCheckIcon,
} from "lucide-react";

import { ComparisonTable } from "@/components/ui/chatcn/comparison-table";
import { POPULATION_LABELS } from "@/lib/validation/medicine-cards";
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

  const products = { left: comparison.left, right: comparison.right };
  const rows = new Map(comparison.rows.map((row) => [row.field_key, row]));
  const population = comparison.population_focus;

  return (
    <ComparisonTable
      attributes={comparison.rows.map((row) => ({ key: row.field_key, label: row.label }))}
      className="border border-border"
      description={population && population !== "general" ? POPULATION_LABELS[population] ?? population : undefined}
      footer={comparison.disclaimer}
      markBest={false}
      options={[
        { id: "left", name: comparison.left.display_name },
        { id: "right", name: comparison.right.display_name },
      ]}
      renderCell={(attribute, option) => {
        const row = rows.get(attribute.key);
        if (!row) return null;
        return (
          <DataCell
            active={active}
            activeCitationId={activeCitationId}
            cell={option.id === "left" ? row.left : row.right}
            citations={citations}
            citationsByLabel={citationsByLabel}
            messageId={messageId}
            onCitationClick={onCitationClick}
          />
        );
      }}
      renderOptionHeader={(option) => <ProductHeader product={option.id === "left" ? products.left : products.right} />}
      title="Comparación de medicamentos DIGEMID"
    />
  );
}

function ProductHeader({ product }: { product: ComparedProduct }) {
  const modeClass =
    product.source_mode === "medicine_card"
      ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
      : product.source_mode === "retrieval"
        ? "border-sky-500/35 bg-sky-500/10 text-sky-700 dark:text-sky-300"
        : product.source_mode === "ambiguous"
          ? "border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300"
          : "border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300";

  return (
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
  );
}

function DataCellCitation({
  active,
  citation,
  citations,
  label,
  messageId,
  onCitationClick,
  sourcePage,
}: {
  active: boolean;
  citation?: Citation;
  citations: Citation[];
  label: string;
  messageId: string;
  onCitationClick?: (citation: Citation, citations: Citation[], messageId: string) => void;
  sourcePage?: number | null;
}) {
  if (citation && onCitationClick) {
    return (
      <button
        className={cn(
          "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-[10.5px] font-semibold transition-colors",
          active
            ? "border-foreground bg-foreground text-background"
            : "border-border bg-muted/60 text-foreground hover:border-foreground/50 hover:bg-muted",
        )}
        onClick={() => onCitationClick(citation, citations, messageId)}
        title={`${citation.source.filename} · pág. ${citation.location.page}`}
        type="button"
      >
        <span>[{label}]</span>
        {sourcePage ? <span className="font-normal opacity-80">p.{sourcePage}</span> : null}
      </button>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/60 px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
      [{label}]
      {sourcePage ? ` p.${sourcePage}` : ""}
    </span>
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
    );
  }

  const citation = cell.citation_label ? citationsByLabel.get(cell.citation_label) : undefined;
  const isCitActive = Boolean(active && citation && activeCitationId === citation.id);

  return (
    <div className="min-w-0 space-y-1.5 wrap-break-word">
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
          <DataCellCitation
            active={isCitActive}
            citation={citation}
            citations={citations}
            label={cell.citation_label}
            messageId={messageId}
            onCitationClick={onCitationClick}
            sourcePage={cell.source_page}
          />
        </div>
      ) : null}
    </div>
  );
}
