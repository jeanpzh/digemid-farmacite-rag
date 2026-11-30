"use client";

import {
  ChevronLeftIcon,
  ChevronRightIcon,
  RotateCcwIcon,
  ZoomInIcon,
  ZoomOutIcon,
} from "lucide-react";
import { Document, Page, pdfjs } from "react-pdf";
import type { TextContent } from "pdfjs-dist/types/src/display/api";
import { useCallback, useMemo, useRef, useState, type ReactNode, type Ref } from "react";

import { getDocumentPdfUrl } from "@/lib/document-url";
import {
  changePdfScale,
  escapeRegExp,
  findPdfPassageRanges,
  getAdjacentPdfPage,
  MAX_PDF_SCALE,
  MIN_PDF_SCALE,
} from "@/lib/pdf-controls";
import type { Citation } from "@/lib/validation/query";

type PdfCitation = {
  excerpt: string;
  location: Pick<Citation["location"], "page">;
  source: Pick<Citation["source"], "documentId" | "documentVersion">;
};

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url
).toString();

const PAGE_WIDTH = 480;
// Horizontal padding of PDF_FRAME_CLASS (p-3) plus its border.
const FRAME_GUTTER = 26;
const PDF_FRAME_CLASS =
  "relative flex aspect-[0.78] w-full max-h-[64dvh] min-h-0 items-start justify-center-safe overflow-auto rounded-xl border border-border bg-surface-inset p-3 shadow-inner";

function PdfPageFrame({ children, ref }: { children: ReactNode; ref?: Ref<HTMLDivElement> }) {
  return <div className={PDF_FRAME_CLASS} ref={ref}>{children}</div>;
}

function escapeHtml(value: string) {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function highlightTextLayer(text: string, snippet: string) {
  const terms = snippet
    .split(/\s+/)
    .map((term) => term.replace(/[^\p{L}\p{N}-]/gu, ""))
    .filter((term) => term.length > 3)
    .slice(0, 12);

  let html = escapeHtml(text);
  for (const term of terms) {
    html = html.replace(
      new RegExp(`(${escapeRegExp(escapeHtml(term))})`, "giu"),
      '<mark class="bg-secondary-foreground/35 text-inherit">$1</mark>'
    );
  }
  return html;
}

function PreviewFallback({ citation, showExcerpt }: { citation: PdfCitation; showExcerpt: boolean }) {
  return (
    <div className="flex min-h-56 flex-col justify-center gap-3 rounded-lg border border-dashed border-border bg-muted/30 p-5">
      <p className="text-xs font-semibold uppercase tracking-[0.16em] text-muted-foreground">
        Vista previa no disponible
      </p>
      {showExcerpt ? (
        <>
          <p className="text-sm leading-6 text-foreground/80">No se pudo cargar el PDF almacenado.</p>
          <blockquote className="border-l-2 border-secondary-foreground/70 pl-3 text-sm leading-6 text-muted-foreground">
            {citation.excerpt}
          </blockquote>
        </>
      ) : null}
    </div>
  );
}

function PdfDocumentViewer({
  citation,
  exactHighlight,
  pdfUrl,
}: {
  citation: PdfCitation;
  exactHighlight: boolean;
  pdfUrl: string;
}) {
  const initialPage = Math.max(1, citation.location.page);
  const [page, setPage] = useState(initialPage);
  const [numPages, setNumPages] = useState<number | null>(null);
  const [scale, setScale] = useState(1);
  const [hasError, setHasError] = useState(false);
  const [citedPageText, setCitedPageText] = useState<TextContent | null>(null);
  const [availableWidth, setAvailableWidth] = useState<number | null>(null);
  const pageFrame = useRef<HTMLDivElement>(null);
  const revealedPassage = useRef(false);
  // Fit the page to narrow containers (phones, bottom sheet) instead of
  // overflowing a fixed 480px canvas.
  const measureRef = useCallback((node: HTMLDivElement | null) => {
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      setAvailableWidth(Math.floor(entry.contentRect.width) - FRAME_GUTTER);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const baseWidth =
    availableWidth === null ? PAGE_WIDTH : Math.max(200, Math.min(PAGE_WIDTH, availableWidth));
  const highlightRanges = useMemo(
    () => citedPageText
      ? findPdfPassageRanges(
          citedPageText.items.map((item) => ("str" in item ? item.str : "")),
          citation.excerpt,
        )
      : null,
    [citedPageText, citation.excerpt],
  );
  const fallback = <PreviewFallback citation={citation} showExcerpt={!exactHighlight} />;

  function revealPassage() {
    const frame = pageFrame.current;
    const mark = frame?.querySelector("mark");
    if (!frame || !mark || revealedPassage.current) return;
    const top = mark.getBoundingClientRect().top - frame.getBoundingClientRect().top;
    frame.scrollTop += top - frame.clientHeight / 2;
    revealedPassage.current = true;
  }

  function renderPage() {
    return (
      <PdfPageFrame ref={pageFrame}>
        <Page
          customTextRenderer={({ itemIndex, str }) => {
            if (!exactHighlight) return highlightTextLayer(str, citation.excerpt);
            const range = page === initialPage ? highlightRanges?.get(itemIndex) : undefined;
            if (!range) return escapeHtml(str);
            const [start, end] = range;
            return `${escapeHtml(str.slice(0, start))}<mark class="bg-amber-300/65 text-inherit">${escapeHtml(str.slice(start, end))}</mark>${escapeHtml(str.slice(end))}`;
          }}
          onGetTextSuccess={exactHighlight && page === initialPage ? setCitedPageText : undefined}
          onRenderTextLayerSuccess={exactHighlight && page === initialPage ? revealPassage : undefined}
          pageNumber={page}
          renderAnnotationLayer
          renderTextLayer
          width={Math.round(baseWidth * scale)}
        />
      </PdfPageFrame>
    );
  }

  if (hasError) {
    return fallback;
  }

  const totalPages = numPages;
  const canGoNext = totalPages !== null && page < totalPages;
  const controlClassName =
    "inline-flex size-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-background hover:text-foreground disabled:pointer-events-none disabled:opacity-35 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-secondary-foreground";
  const pdf = (
    <Document
      error={fallback}
      file={pdfUrl}
      loading={
        <PdfPageFrame>
          <div className="absolute inset-2 flex items-center justify-center rounded-md bg-muted/30 text-sm text-muted-foreground">
            Cargando página {initialPage}...
          </div>
        </PdfPageFrame>
      }
      onLoadError={() => setHasError(true)}
      onLoadSuccess={(document) => {
        setNumPages(document.numPages);
        setPage((currentPage) =>
          getAdjacentPdfPage(currentPage, 0, document.numPages),
        );
      }}
    >
      {renderPage()}
    </Document>
  );

  return (
    <div className="space-y-2" ref={measureRef}>
      <div className="rounded-xl border border-border bg-card px-2.5 py-2 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-0.5">
            <button
              aria-label="Página anterior"
              className={controlClassName}
              disabled={page <= 1}
              onClick={() =>
                setPage((currentPage) =>
                  getAdjacentPdfPage(currentPage, -1, totalPages ?? 1),
                )
              }
              type="button"
            >
              <ChevronLeftIcon className="size-4" aria-hidden="true" />
            </button>
            <span className="min-w-20 text-center text-[11px] font-medium tabular-nums text-foreground">
              Página {page} de {totalPages ?? "—"}
            </span>
            <button
              aria-label="Página siguiente"
              className={controlClassName}
              disabled={!canGoNext}
              onClick={() =>
                setPage((currentPage) =>
                  getAdjacentPdfPage(currentPage, 1, totalPages ?? 1),
                )
              }
              type="button"
            >
              <ChevronRightIcon className="size-4" aria-hidden="true" />
            </button>
          </div>
          <div className="flex items-center gap-0.5 sm:border-l sm:border-border sm:pl-2">
            <button
              aria-label="Reducir zoom"
              className={controlClassName}
              disabled={scale <= MIN_PDF_SCALE}
              onClick={() => setScale((current) => changePdfScale(current, -0.25))}
              type="button"
            >
              <ZoomOutIcon className="size-3.5" aria-hidden="true" />
            </button>
            <button
              aria-label="Restablecer zoom"
              className="min-h-8 min-w-12 rounded-md px-1 text-[10px] tabular-nums text-muted-foreground hover:bg-muted hover:text-foreground"
              onClick={() => setScale(1)}
              type="button"
            >
              {Math.round(scale * 100)}%
            </button>
            <button
              aria-label="Aumentar zoom"
              className={controlClassName}
              disabled={scale >= MAX_PDF_SCALE}
              onClick={() => setScale((current) => changePdfScale(current, 0.25))}
              type="button"
            >
              <ZoomInIcon className="size-3.5" aria-hidden="true" />
            </button>
            <button
              aria-label="Restablecer vista"
              className={controlClassName}
              onClick={() => {
                setPage(initialPage);
                setScale(1);
              }}
              type="button"
            >
              <RotateCcwIcon className="size-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>
      {pdf}
    </div>
  );
}

export function PdfPreview({ citation, exactHighlight = false }: { citation: PdfCitation; exactHighlight?: boolean }) {
  const pdfUrl = getDocumentPdfUrl(
    citation.source.documentId,
    citation.source.documentVersion,
  );

  if (!pdfUrl) {
    return <PreviewFallback citation={citation} showExcerpt={!exactHighlight} />;
  }

  return (
    <PdfDocumentViewer
      citation={citation}
      exactHighlight={exactHighlight}
      key={`${pdfUrl}:${citation.location.page}`}
      pdfUrl={pdfUrl}
    />
  );
}
