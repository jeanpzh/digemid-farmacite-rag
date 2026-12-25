"use client"

import * as React from "react"
import type { DocumentSource } from "@/components/ui/chatcn/document-viewer"
import { FileTextIcon } from "@/lib/chatcn-icons"
import { cn } from "@/lib/utils"

/* -------------------------------------------------------------------------------------------------
 * Types
 * -----------------------------------------------------------------------------------------------*/

interface SourceDocumentProps extends Omit<React.ComponentProps<"button">, "children"> {
  document: DocumentSource
  page?: number
  /** Marks the chip whose document is showing in your own viewer. */
  active?: boolean
  viewer?: "none"
  onOpen?: () => void
}

function SourceDocument({
  document: doc,
  page,
  active = false,
  viewer,
  onOpen,
  className,
  onClick,
  ...props
}: SourceDocumentProps) {
  void viewer
  return (
    <button
      type="button"
      data-slot="source-document"
      data-variant="chip"
      aria-pressed={active}
      data-active={active || undefined}
      onClick={(event) => {
        onClick?.(event)
        if (event.defaultPrevented) return
        onOpen?.()
      }}
      className={cn(
        "chatcn-focus rounded-chatcn-sm bg-chatcn-fill text-chatcn-fg-muted relative ms-1 inline-flex h-6 max-w-64 items-center gap-1.5 px-1.5 align-middle",
        // Selected chip: the accent (ink by default) is allowed on selection, so themes recolor it.
        "data-[active]:bg-chatcn-accent data-[active]:text-chatcn-accent-fg data-[active]:[&_span]:text-chatcn-accent-fg",
        "chatcn-text-12 font-medium select-none",
        "ease-chatcn-standard transition-[background-color,color,scale] duration-150",
        "hover:bg-chatcn-fill-active hover:text-chatcn-fg data-[active]:hover:bg-chatcn-accent data-[active]:hover:text-chatcn-accent-fg active:scale-(--chatcn-press-scale) active:duration-100",
        "after:absolute after:-inset-1 after:content-[''] pointer-coarse:after:-inset-2.5",
        className,
      )}
      {...props}
    >
      <span className="sr-only">Open </span>
      <FileTextIcon aria-hidden="true" className="size-3.5 shrink-0" />{" "}
      <span className="min-w-0 truncate">{doc.title}</span>
      {page ? " " : null}
      {page ? (
        <span className="text-chatcn-fg-subtle shrink-0 font-normal tabular-nums">
          p.&nbsp;{page}
        </span>
      ) : null}
    </button>
  )
}

export type { SourceDocumentProps }
export { SourceDocument }
