"use client"

import * as React from "react"
import { ArrowRightIcon } from "@/lib/chatcn-icons"
import { cn } from "@/lib/utils"

type SuggestionsVariant = "chips" | "rows"

const SuggestionsContext = React.createContext<SuggestionsVariant>("chips")

/* -------------------------------------------------------------------------------------------------
 * Suggestions
 * -----------------------------------------------------------------------------------------------*/

interface SuggestionsProps extends React.ComponentProps<"div"> {
  variant?: SuggestionsVariant
}

/**
 * Starter prompts and follow-ups. Items stagger in 40 ms apart, once, when the list mounts. Under
 * reduced motion they fade without moving.
 */
function Suggestions({
  variant = "chips",
  className,
  children,
  ...props
}: SuggestionsProps) {
  const listRef = React.useRef<HTMLDivElement>(null)

  // One-shot entrance with WAAPI: no keyframe on rapidly changing state, nothing on re-render.
  // Layout effect so the backwards fill applies before the first paint (no one-frame flash).
  React.useLayoutEffect(() => {
    const list = listRef.current
    if (!list?.animate) return
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
    const items = Array.from(list.querySelectorAll<HTMLElement>('[data-slot="suggestion"]'))
    const animations = items.slice(0, 6).map((item, i) =>
      item.animate(
        reduce
          ? [{ opacity: 0 }, { opacity: 1 }]
          : [
              { opacity: 0, transform: "translateY(4px)" },
              { opacity: 1, transform: "none" },
            ],
        {
          duration: reduce ? 150 : 200,
          delay: reduce ? 0 : i * 40,
          easing: "cubic-bezier(0.23, 1, 0.32, 1)",
          fill: "backwards",
        },
      ),
    )
    return () => {
      for (const a of animations) a.cancel()
    }
  }, [])

  return (
    <SuggestionsContext.Provider value={variant}>
      <div
        data-slot="suggestions"
        data-variant={variant}
        className={cn("flex min-w-0 flex-col gap-2", className)}
        {...props}
      >
        {/* biome-ignore lint/a11y/useSemanticElements: a group of buttons, not a form fieldset */}
        <div
          ref={listRef}
          role="group"
          aria-label="Suggestions"
          className={variant === "chips" ? "flex flex-wrap gap-2" : "divide-chatcn-border flex flex-col divide-y"}
        >
          {children}
        </div>
      </div>
    </SuggestionsContext.Provider>
  )
}

/* -------------------------------------------------------------------------------------------------
 * Suggestion
 * -----------------------------------------------------------------------------------------------*/

interface SuggestionProps extends Omit<React.ComponentProps<"button">, "onSelect"> {
  /** A 16 px icon before the label. */
  icon?: React.ReactNode
  /** The prompt this suggestion stands for. Passed to `onSelect`; defaults to the text label. */
  value?: string
  onSelect?: (value: string) => void
}

/** One suggestion. A real button: Enter and Space pick it. */
function Suggestion({
  icon,
  value,
  onSelect,
  onClick,
  className,
  children,
  ...props
}: SuggestionProps) {
  const variant = React.useContext(SuggestionsContext)

  const base = cn(
    "chatcn-focus text-start select-none",
    "ease-chatcn-standard transition-[background-color,color,box-shadow,scale] duration-150",
  )

  return (
    <button
      type="button"
      data-slot="suggestion"
      onClick={(event) => {
        onClick?.(event)
        if (event.defaultPrevented) return
        onSelect?.(value ?? (typeof children === "string" ? children : ""))
      }}
      className={cn(
        base,
        variant === "chips" &&
          cn(
            "chatcn-press chatcn-text-13 inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 font-medium whitespace-nowrap",
            "bg-chatcn-card text-chatcn-fg-muted shadow-chatcn-xs hover:bg-chatcn-fill-hover hover:text-chatcn-fg",
            "[&_svg]:text-chatcn-fg-subtle pointer-coarse:h-11 pointer-coarse:px-4 [&_svg]:size-3.5",
          ),
        variant === "rows" &&
          cn(
            "group/suggestion chatcn-text-14 flex min-h-11 w-full items-center gap-3 py-2.5",
            "text-chatcn-fg-muted hover:text-chatcn-fg focus-visible:outline-offset-0",
            "[&_svg]:text-chatcn-fg-subtle [&_svg]:size-4 [&_svg]:shrink-0",
          ),
        className,
      )}
      {...props}
    >
      {variant === "rows" ? (
        <>
          {icon}
          <span className="flex min-w-0 flex-1 flex-col gap-0.5">
            <span className="text-pretty">{children}</span>
          </span>
          <ArrowRightIcon
            aria-hidden="true"
            className="group-hover/suggestion:text-chatcn-fg transition-colors duration-150 rtl:-scale-x-100"
          />
        </>
      ) : (
        <>
          {icon}
          {children}
        </>
      )}
    </button>
  )
}

export type { SuggestionProps, SuggestionsProps, SuggestionsVariant }
export { Suggestion, Suggestions }
