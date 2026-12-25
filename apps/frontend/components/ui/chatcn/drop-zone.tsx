"use client"

import * as React from "react"
import { createPortal } from "react-dom"
import {
  type DropState,
  type FileRejection,
  type UseChatcnFileDropOptions,
  useChatcnFileDrop,
} from "@/hooks/use-chatcn-file-drop"
import { BanIcon, UploadIcon } from "@/lib/chatcn-icons"
import { cn } from "@/lib/utils"

/* -------------------------------------------------------------------------------------------------
 * Overlay
 * -----------------------------------------------------------------------------------------------*/

interface DropZoneOverlayProps extends React.ComponentProps<"div"> {
  state: DropState
  label?: React.ReactNode
  hint?: React.ReactNode
  rejectLabel?: React.ReactNode
  accept?: string
  /** `contained` fills its positioned parent; `page` covers the viewport. */
  variant?: "contained" | "page"
}

function DropZoneOverlay({
  state,
  label,
  hint,
  rejectLabel,
  accept,
  variant = "contained",
  className,
  ...props
}: DropZoneOverlayProps) {
  const visible = state !== "idle"
  const reject = state === "reject"
  void accept
  const page = variant === "page"
  const title = reject ? rejectLabel : label
  const sub = reject ? null : hint

  return (
    <div
      aria-hidden="true"
      data-slot="drop-zone-overlay"
      data-drop-state={state}
      data-variant={variant}
      className={cn(
        "pointer-events-none grid place-items-center",
        page ? "fixed inset-0 z-50 p-3" : "absolute inset-0 z-10 rounded-[inherit] p-2",
        page
          ? "bg-[color-mix(in_oklch,var(--chatcn-bg)_88%,transparent)]"
          : "bg-[color-mix(in_oklch,var(--chatcn-card)_94%,transparent)]",
        "ease-chatcn-out transition-[opacity,visibility] duration-150 motion-reduce:duration-100",
        visible ? "visible opacity-100" : "invisible opacity-0",
        className,
      )}
      {...props}
    >
      <div
        className={cn(
          "border-chatcn-border-strong grid size-full place-items-center border border-dashed",
          // Concentric: 12 px inset plus 12 px radius fits a 24 px window corner; 8 plus 8 fits 16.
          page ? "rounded-chatcn-lg border-2" : "rounded-chatcn-md",
          reject && "border-solid",
        )}
      >
        <div
          className={cn(
            "flex flex-col items-center gap-1.5 px-4 text-center",
            "ease-chatcn-out transition-[scale] duration-150 motion-reduce:scale-none!",
            visible ? "scale-100" : "scale-98",
          )}
        >
          <span
            key={reject ? "reject" : "accept"}
            className={cn(
              "grid place-items-center motion-safe:animate-[chatcn-swap_150ms_var(--chatcn-ease-out)]",
              page ? "mb-1 [&_svg]:size-6" : "[&_svg]:size-5",
              reject ? "text-chatcn-red" : "text-chatcn-fg",
            )}
          >
            {reject ? <BanIcon /> : <UploadIcon />}
          </span>
          <p
            className={cn(
              "text-chatcn-fg font-medium text-balance!",
              page ? "chatcn-text-20" : "chatcn-text-14",
            )}
          >
            {title}
          </p>
          {sub ? (
            <p
              className={cn(
                "text-chatcn-fg-subtle tabular-nums",
                page ? "chatcn-text-14" : "chatcn-text-13",
              )}
            >
              {sub}
            </p>
          ) : null}
        </div>
      </div>
    </div>
  )
}

/* -------------------------------------------------------------------------------------------------
 * DropZonePage
 * -----------------------------------------------------------------------------------------------*/

interface DropZonePageProps extends Omit<UseChatcnFileDropOptions, "target"> {
  label?: React.ReactNode
  hint?: React.ReactNode
  rejectLabel?: React.ReactNode
  className?: string
}

const subscribeNoop = () => () => {}

/** Listens on the whole window and covers the page while files are dragged anywhere over it. */
function DropZonePage({ label, hint, rejectLabel, className, ...options }: DropZonePageProps) {
  const { state } = useChatcnFileDrop({ ...options, target: "window" })
  const mounted = React.useSyncExternalStore(subscribeNoop, () => true, () => false)
  if (!mounted) return null
  return createPortal(
    <DropZoneOverlay
      variant="page"
      state={state}
      label={label}
      hint={hint}
      rejectLabel={rejectLabel}
      className={className}
    />,
    document.body,
  )
}

export type { DropState, DropZoneOverlayProps, DropZonePageProps, FileRejection }
export { DropZoneOverlay, DropZonePage }
