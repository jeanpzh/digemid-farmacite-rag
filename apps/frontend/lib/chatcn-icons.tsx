import {
  type CSSProperties,
  createElement,
  type ForwardRefExoticComponent,
  forwardRef,
  type RefAttributes,
  type SVGAttributes,
} from "react"

/** Shape elements an icon may contain. */
export type IconElement = "path" | "circle" | "rect" | "ellipse" | "line" | "polyline" | "polygon"

/** An icon's drawing: a flat list of [element, attributes] pairs, lucide compatible. */
export type IconNode = ReadonlyArray<readonly [IconElement, Readonly<Record<string, string>>]>

export interface IconProps extends SVGAttributes<SVGSVGElement> {
  /** Width and height. Number means px. Default 24. */
  size?: number | string
  /** Stroke width in viewBox units (24 grid). Default 1.5. */
  strokeWidth?: number | string
  /** Keep the rendered stroke at `strokeWidth` px at any size. */
  absoluteStrokeWidth?: boolean
  /** Stroke color. Default currentColor. */
  color?: string
  /** Accessible name. Renders <title> and sets role="img"; without it the icon is aria-hidden. */
  title?: string
  /**
   * Draw the icon stroke by stroke (needs `chatcn-icons/draw.css` imported once, or the chatcn
   * theme, which carries the same rules). `"hover"`: when the icon is hovered or focused.
   * `"parent"` (or `true`): when the nearest `button`, `a`, `[role=button]` or
   * `[data-icon-trigger]` is. `"mount"`: once, when it appears. Reduced motion keeps the icon
   * still. Without the prop nothing is added.
   */
  draw?: boolean | IconDraw
}

/** When an icon draws itself. */
export type IconDraw = "hover" | "parent" | "mount"

export type Icon = ForwardRefExoticComponent<IconProps & RefAttributes<SVGSVGElement>>

/** Drop-in aliases for code migrating from lucide-react. */
export type LucideIcon = Icon
export type LucideProps = IconProps

const toPascal = (name: string): string =>
  name
    .split("-")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join("")

/**
 * Builds a React icon component from an icon node.
 * `name` is the kebab-case icon name, used for the class `chatcn-icon-<name>` and displayName.
 */
export function createIcon(name: string, iconNode: IconNode): Icon {
  // biome-ignore lint/correctness/noComponentHookFactories: runs once per icon at module load
  const Component = forwardRef<SVGSVGElement, IconProps>(function ChatcnIcon(
    {
      size = 24,
      strokeWidth = 1.5,
      absoluteStrokeWidth = false,
      color = "currentColor",
      title,
      draw,
      className,
      children,
      ...rest
    },
    ref,
  ) {
    const stroke = absoluteStrokeWidth
      ? (Number(strokeWidth) * 24) / Number.parseFloat(String(size))
      : strokeWidth
    const labelled = Boolean(title || rest["aria-label"] || rest["aria-labelledby"])
    const drawMode = draw === true ? "parent" : draw || undefined
    return createElement(
      "svg",
      {
        ref,
        xmlns: "http://www.w3.org/2000/svg",
        width: size,
        height: size,
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: color,
        strokeWidth: stroke,
        strokeLinecap: "round",
        strokeLinejoin: "round",
        "data-slot": "icon",
        className: className
          ? `chatcn-icon chatcn-icon-${name} ${className}`
          : `chatcn-icon chatcn-icon-${name}`,
        ...(labelled ? { role: "img" } : { "aria-hidden": true }),
        ...(drawMode ? { "data-draw": drawMode } : null),
        ...rest,
      },
      title ? createElement("title", null, title) : null,
      ...iconNode.map(([tag, attrs], i) =>
        createElement(
          tag,
          drawMode
            ? // Path order is draw order: each path's index staggers it (draw.css caps it at 3).
              { key: i, ...attrs, pathLength: 1, style: { "--ci-i": i } as CSSProperties }
            : { key: i, ...attrs },
        ),
      ),
      children,
    )
  })
  Component.displayName = `${toPascal(name)}Icon`
  return Component
}

export const ArrowDownIcon: Icon = createIcon("arrow-down", [
  ["path", { d: "m5.5 12.5 4.73 4.73a2.5 2.5 0 0 0 3.54 0l4.73-4.73" }],
  ["path", { d: "M12 5v9" }],
])

export const ArrowDownRightIcon: Icon = createIcon("arrow-down-right", [
  ["path", { d: "M17 7v7.5a2.5 2.5 0 0 1-2.5 2.5H7" }],
  ["path", { d: "m7 7 6.46 6.46" }],
])

export const ArrowRightIcon: Icon = createIcon("arrow-right", [
  ["path", { d: "m12.5 18.5 4.73-4.73a2.5 2.5 0 0 0 0-3.54L12.5 5.5" }],
  ["path", { d: "M5 12h9" }],
])

export const ArrowUpIcon: Icon = createIcon("arrow-up", [
  ["path", { d: "m18.5 11.5-4.73-4.73a2.5 2.5 0 0 0-3.54 0L5.5 11.5" }],
  ["path", { d: "M12 19v-9" }],
])

export const ArrowUpDownIcon: Icon = createIcon("arrow-up-down", [
  ["path", { d: "M10.5 7.25 8.41 5.16a2 2 0 0 0-2.82 0L3.5 7.25" }],
  ["path", { d: "M7 20.25V8" }],
  ["path", { d: "m13.5 16.75 2.09 2.09a2 2 0 0 0 2.82 0l2.09-2.09" }],
  ["path", { d: "M17 3.75V16" }],
])

export const ArrowUpRightIcon: Icon = createIcon("arrow-up-right", [
  ["path", { d: "M7 7h7.5A2.5 2.5 0 0 1 17 9.5V17" }],
  ["path", { d: "m7 17 6.46-6.46" }],
])

export const BanIcon: Icon = createIcon("ban", [
  ["path", { d: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0" }],
  ["path", { d: "m7.76 7.76 8.48 8.48" }],
])

export const CheckIcon: Icon = createIcon("check", [
  ["path", { d: "m4.5 12.75 3.23 3.23a2.5 2.5 0 0 0 3.54 0l8.48-8.48" }],
])

export const ChevronDownIcon: Icon = createIcon("chevron-down", [
  ["path", { d: "m6 9.25 4.23 4.23a2.5 2.5 0 0 0 3.54 0L18 9.25" }],
])

export const ChevronLeftIcon: Icon = createIcon("chevron-left", [
  ["path", { d: "m14.75 6-4.23 4.23a2.5 2.5 0 0 0 0 3.54L14.75 18" }],
])

export const ChevronRightIcon: Icon = createIcon("chevron-right", [
  ["path", { d: "m9.25 18 4.23-4.23a2.5 2.5 0 0 0 0-3.54L9.25 6" }],
])

export const CircleIcon: Icon = createIcon("circle", [
  ["path", { d: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0" }],
])

export const CircleAlertIcon: Icon = createIcon("circle-alert", [
  ["path", { d: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0" }],
  ["path", { d: "M12 7.75v5" }],
  ["path", { d: "M12 16.25h.01" }],
])

export const CircleXIcon: Icon = createIcon("circle-x", [
  ["path", { d: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0" }],
  ["path", { d: "m9 9 6 6" }],
  ["path", { d: "m15 9-6 6" }],
])

export const CopyIcon: Icon = createIcon("copy", [
  [
    "path",
    {
      d: "M11.5 9h7a2.5 2.5 0 0 1 2.5 2.5v7a2.5 2.5 0 0 1-2.5 2.5h-7A2.5 2.5 0 0 1 9 18.5v-7A2.5 2.5 0 0 1 11.5 9",
    },
  ],
  ["path", { d: "M6 15h-.5A2.5 2.5 0 0 1 3 12.5v-7A2.5 2.5 0 0 1 5.5 3h7A2.5 2.5 0 0 1 15 5.5V6" }],
])

export const ExternalLinkIcon: Icon = createIcon("external-link", [
  ["path", { d: "M10.5 6.5h-4a3 3 0 0 0-3 3v8a3 3 0 0 0 3 3h8a3 3 0 0 0 3-3v-4" }],
  ["path", { d: "M14.5 3.5H18A2.5 2.5 0 0 1 20.5 6v3.5" }],
  ["path", { d: "m10.5 13.5 6.46-6.46" }],
])

export const FileTextIcon: Icon = createIcon("file-text", [
  [
    "path",
    {
      d: "M7 2.5h5.88a1.5 1.5 0 0 1 1.06.44l5.12 5.12a1.5 1.5 0 0 1 .44 1.06V19a2.5 2.5 0 0 1-2.5 2.5H7A2.5 2.5 0 0 1 4.5 19V5A2.5 2.5 0 0 1 7 2.5",
    },
  ],
  ["path", { d: "M13.5 3.25v3.5a1.75 1.75 0 0 0 1.75 1.75h3.5" }],
  ["path", { d: "M8.25 12.5h7.5" }],
  ["path", { d: "M8.25 16.5h7.5" }],
  ["path", { d: "M8.25 8.5H10" }],
])

export const MinusIcon: Icon = createIcon("minus", [["path", { d: "M5 12h14" }]])

export const PaperclipIcon: Icon = createIcon("paperclip", [
  [
    "path",
    {
      d: "m14.81 7.92-6.36 6.36a1.75 1.75 0 0 0 0 2.47 1.75 1.75 0 0 0 2.47 0l7.07-7.07a3.5 3.5 0 0 0 0-4.95 3.5 3.5 0 0 0-4.95 0L5.97 11.8a5.25 5.25 0 0 0 0 7.43 5.25 5.25 0 0 0 7.43 0l4.95-4.95",
    },
  ],
])

export const RotateCcwIcon: Icon = createIcon("rotate-ccw", [
  ["path", { d: "M5.49 17.46A8.5 8.5 0 1 0 6.54 5.49" }],
  ["path", { d: "m8.21 8.65-2.94-.26a2 2 0 0 1-1.82-2.16l.26-2.94" }],
])

export const TriangleAlertIcon: Icon = createIcon("triangle-alert", [
  [
    "path",
    {
      d: "m13.74 4.64 6.95 12.17a2 2 0 0 1-1.74 2.99H5.05a2 2 0 0 1-1.74-2.99l6.95-12.17a2 2 0 0 1 3.48 0",
    },
  ],
  ["path", { d: "M12 9.25V13" }],
  ["path", { d: "M12 16.25h.01" }],
])

export const UploadIcon: Icon = createIcon("upload", [
  ["path", { d: "M3.5 15v2.5a3 3 0 0 0 3 3h11a3 3 0 0 0 3-3V15" }],
  ["path", { d: "m16.5 8-3.09-3.09a2 2 0 0 0-2.82 0L7.5 8" }],
  ["path", { d: "M12 15.5V8" }],
])

export const XIcon: Icon = createIcon("x", [
  ["path", { d: "m6 6 12 12" }],
  ["path", { d: "m18 6-3.88 3.88" }],
  ["path", { d: "M9.88 14.12 6 18" }],
])
