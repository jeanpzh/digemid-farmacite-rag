"use client";

import dynamic from "next/dynamic";
import type { ReactNode } from "react";

import { DocumentViewer } from "@/components/ui/chatcn/document-viewer";
import { getDocumentPdfUrl } from "@/lib/document-url";
import type { Citation } from "@/lib/validation/rag-stream";

const PdfPreview = dynamic(
  () => import("@/components/query/pdf-preview").then((module) => module.PdfPreview),
  { ssr: false, loading: () => <p role="status">Cargando PDF…</p> },
);

export type MedicineEvidenceSource = Pick<Citation, "id" | "excerpt"> & {
  location: Pick<Citation["location"], "page">;
  source: Omit<Citation["source"], "chunkId">;
};

export function MedicineEvidence({
  evidence,
  onClose,
  renderTitle,
}: {
  evidence: MedicineEvidenceSource;
  onClose: () => void;
  renderTitle?: (title: ReactNode) => ReactNode;
}) {
  const { documentId, documentVersion, filename, url } = evidence.source;
  const pdfUrl = getDocumentPdfUrl(documentId, documentVersion);
  const page = evidence.location.page;

  return (
    <DocumentViewer
      className="h-full"
      document={{ title: filename, url: pdfUrl ? `${pdfUrl}#page=${page}` : url ?? undefined }}
      onClose={onClose}
      preview={
        <div className="space-y-3">
          {evidence.excerpt.trim() ? (
            <blockquote className="border-s-2 border-chatcn-accent ps-3 text-sm leading-relaxed">
              {evidence.excerpt}
            </blockquote>
          ) : null}
          <PdfPreview citation={evidence} exactHighlight key={evidence.id} />
        </div>
      }
      renderTitle={renderTitle}
    />
  );
}
