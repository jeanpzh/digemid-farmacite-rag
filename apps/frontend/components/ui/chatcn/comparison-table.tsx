"use client"

import * as React from "react"
import { cn } from "@/lib/utils"

/* -------------------------------------------------------------------------------------------------
 * Types
 * -----------------------------------------------------------------------------------------------*/

interface ComparisonAttribute {
  key: string
  label: string
}

interface ComparisonOption {
  id: string
  name: string
}

interface ComparisonTableProps extends Omit<React.ComponentProps<"div">, "title" | "onSelect"> {
  title?: React.ReactNode
  description?: React.ReactNode
  options?: ComparisonOption[]
  attributes?: ComparisonAttribute[]
  markBest?: false
  renderOptionHeader: (option: ComparisonOption) => React.ReactNode
  renderCell: (attribute: ComparisonAttribute, option: ComparisonOption) => React.ReactNode
  footer?: React.ReactNode
}

function ComparisonTable({
  title,
  description,
  options: optionsProp,
  attributes: attributesProp,
  markBest,
  renderOptionHeader,
  renderCell,
  footer,
  className,
  ...props
}: ComparisonTableProps) {
  void markBest
  const options = React.useMemo(
    () => (optionsProp ?? []).filter((o) => o && typeof o.name === "string"),
    [optionsProp],
  )
  const attributes = React.useMemo(
    () => (attributesProp ?? []).filter((a) => a && typeof a.key === "string" && a.label),
    [attributesProp],
  )
  // On a phone the options scroll under the pinned attribute column: the far edge fades while more
  // options hide behind it, and the table joins the tab order only when it actually scrolls.
  const scrollerRef = React.useRef<HTMLElement>(null)
  const [overflow, setOverflow] = React.useState({ scrolls: false, more: false, rtl: false })
  React.useEffect(() => {
    const el = scrollerRef.current
    if (!el) return
    const measure = () => {
      const x = Math.abs(el.scrollLeft)
      const next = {
        scrolls: el.scrollWidth > el.clientWidth + 1,
        more: x + el.clientWidth < el.scrollWidth - 1,
        rtl: getComputedStyle(el).direction === "rtl",
      }
      setOverflow((prev) =>
        prev.scrolls === next.scrolls && prev.more === next.more && prev.rtl === next.rtl
          ? prev
          : next,
      )
    }
    measure()
    el.addEventListener("scroll", measure, { passive: true })
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => {
      el.removeEventListener("scroll", measure)
      ro.disconnect()
    }
  }, [options.length])
  const fade = overflow.more
    ? `linear-gradient(to ${overflow.rtl ? "left" : "right"}, black calc(100% - 2rem), transparent)`
    : undefined
  const colClass = "min-w-36 px-3 align-top last:pe-4"

  return (
    <div
      data-slot="comparison-table"
      className={cn(
        "chatcn-text-14 text-chatcn-fg flex min-w-0 flex-col",
        "rounded-chatcn-lg bg-chatcn-card shadow-chatcn-sm overflow-hidden",
        className,
      )}
      {...props}
    >
      {title || description ? (
        <div className="flex flex-col gap-0.5 px-4 pt-4 pb-3">
          {title ? <h3 className="font-medium text-balance">{title}</h3> : null}
          {description ? (
            <p className="chatcn-text-13 text-chatcn-fg-subtle text-pretty">{description}</p>
          ) : null}
        </div>
      ) : null}

      <section
        ref={scrollerRef}
        data-overflow={overflow.more ? "end" : undefined}
        className="chatcn-scroll relative min-w-0 overflow-x-auto overscroll-x-contain"
        style={fade ? { maskImage: fade, WebkitMaskImage: fade } : undefined}
        tabIndex={overflow.scrolls ? 0 : undefined}
        aria-label={typeof title === "string" ? title : "Comparison"}
      >
        <table className="chatcn-text-13 w-full border-separate border-spacing-0">
          {typeof title === "string" ? <caption className="sr-only">{title}</caption> : null}
          <thead>
            <tr>
              <th
                scope="col"
                className="bg-chatcn-card sticky start-0 z-[1] w-40 min-w-32 text-start align-bottom font-normal ps-4 pe-3"
              >
                <span className="sr-only">Attribute</span>
              </th>
              {options.map((o) => (
                <th
                  key={o.id}
                  scope="col"
                  className={cn(colClass, "pt-3 pb-3 text-start font-normal")}
                >
                  {renderOptionHeader(o)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {attributes.map((attr) => (
              <tr key={attr.key}>
                <th
                  scope="row"
                  className="bg-chatcn-card border-chatcn-border sticky start-0 z-[1] border-t py-2.5 text-start align-top font-normal ps-4 pe-3"
                >
                  <span className="text-chatcn-fg-muted block">{attr.label}</span>
                </th>
                {options.map((o) => (
                  <td
                    key={o.id}
                    className={cn(colClass, "border-chatcn-border border-t py-2.5 text-chatcn-fg")}
                  >
                    {renderCell(attr, o)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {footer ? (
        <p className="chatcn-text-12 text-chatcn-fg-subtle text-pretty border-chatcn-border border-t px-4 py-3">
          {footer}
        </p>
      ) : null}
    </div>
  )
}

export type { ComparisonAttribute, ComparisonOption, ComparisonTableProps }
export { ComparisonTable }
