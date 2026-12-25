"use client"

import * as React from "react"
import { Button } from "@/components/ui/chatcn/button"
import { ExternalLinkIcon, FileTextIcon, XIcon } from "@/lib/chatcn-icons"
import { cn } from "@/lib/utils"

/* -------------------------------------------------------------------------------------------------
 * Types
 * -----------------------------------------------------------------------------------------------*/

interface DocumentSource {
  title: string
  /** Link to the original file. Adds an Open original action. */
  url?: string
}

interface DocumentViewerProps extends Omit<React.ComponentProps<"div">, "children"> {
  document: DocumentSource
  /** Shows a close button in the header. */
  onClose?: () => void
  /** Header title element, for example a dialog title. Defaults to a plain heading. */
  renderTitle?: (title: React.ReactNode) => React.ReactNode
  preview: React.ReactNode
}

function DocumentViewer({
  document: doc,
  onClose,
  renderTitle,
  preview,
  className,
  ...props
}: DocumentViewerProps) {
  const title = (
    <span className="flex min-w-0 flex-col">
      <span className="chatcn-text-14 text-chatcn-fg truncate font-medium">{doc.title}</span>
    </span>
  )

  return (
    <div
      data-slot="document-viewer"
      className={cn("bg-chatcn-bg-subtle text-chatcn-fg flex min-h-0 min-w-0 flex-col", className)}
      {...props}
    >
      <header className="bg-chatcn-surface border-chatcn-border flex h-14 shrink-0 items-center gap-3 border-b ps-4 pe-2">
        <FileTextIcon aria-hidden="true" className="text-chatcn-fg-subtle size-4 shrink-0" />
        <div className="min-w-0 flex-1">{renderTitle ? renderTitle(title) : title}</div>
        {doc.url || onClose ? (
          <span aria-hidden="true" className="bg-chatcn-border mx-1 h-5 w-px shrink-0" />
        ) : null}
        {doc.url ? (
          <a
            href={doc.url}
            target="_blank"
            rel="noreferrer"
            aria-label="Abrir documento original"
            title="Abrir documento original"
            className="chatcn-focus rounded-chatcn-md text-chatcn-fg-muted hover:bg-chatcn-fill-hover hover:text-chatcn-fg inline-flex size-7 items-center justify-center transition-colors duration-150 pointer-coarse:size-11 [&_svg]:size-4"
          >
            <ExternalLinkIcon />
          </a>
        ) : null}
        {onClose ? (
          <Button
            size="icon-sm"
            aria-label="Cerrar evidencia"
            onClick={onClose}
            className="pointer-coarse:size-11"
          >
            <XIcon />
          </Button>
        ) : null}
      </header>

      <section
        // biome-ignore lint/a11y/noNoninteractiveTabindex: allow keyboard scrolling of the preview
        tabIndex={0}
        aria-label={`Documento: ${doc.title}`}
        className="chatcn-focus chatcn-scroll min-h-0 flex-1 overflow-y-auto px-3 py-4 outline-none focus-visible:-outline-offset-2 sm:px-6 sm:py-6"
      >
        {preview}
      </section>
    </div>
  )
}

export type { DocumentSource, DocumentViewerProps }
export { DocumentViewer }
