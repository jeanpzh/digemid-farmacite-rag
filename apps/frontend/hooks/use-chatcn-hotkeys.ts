"use client"

import * as React from "react"

/* -------------------------------------------------------------------------------------------------
 * Hotkey strings
 *
 * A hotkey is a `+` separated combo, case insensitive: `mod+k`, `mod+shift+o`, `mod+/`, `shift+?`,
 * `escape`, `/`. `mod` is Cmd on Apple platforms and Ctrl everywhere else, so one binding works on
 * every keyboard. Several combos can share a handler: `"mod+k, mod+p"`.
 * -----------------------------------------------------------------------------------------------*/

type HotkeyHandler = (event: KeyboardEvent) => void

interface HotkeyOptions {
  /** Skip the binding without unbinding it. */
  enabled?: boolean
}

type HotkeyMap = Record<string, HotkeyHandler | ({ handler: HotkeyHandler } & HotkeyOptions)>

interface ParsedHotkey {
  key: string
  mod: boolean
  meta: boolean
  ctrl: boolean
  shift: boolean
  alt: boolean
}

/** True on macOS, iOS and iPadOS, where `mod` means Cmd. */
function isApplePlatform() {
  if (typeof navigator === "undefined") return false
  const platform =
    (navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData?.platform ??
    navigator.platform ??
    ""
  return /mac|iphone|ipad|ipod/i.test(platform)
}

const KEY_ALIASES: Record<string, string> = {
  esc: "escape",
  return: "enter",
  space: " ",
  up: "arrowup",
  down: "arrowdown",
  left: "arrowleft",
  right: "arrowright",
  del: "delete",
  plus: "+",
  // "," separates alternative combos, so the comma key is spelled out: `mod+comma`.
  comma: ",",
}

function parseHotkey(combo: string): ParsedHotkey {
  // A trailing "+" is the plus key itself, so `mod++` is Cmd and plus.
  const parts = combo.trim().toLowerCase().replace(/\+\+$/, "+plus").split("+")
  const parsed: ParsedHotkey = {
    key: "",
    mod: false,
    meta: false,
    ctrl: false,
    shift: false,
    alt: false,
  }
  for (const raw of parts) {
    const part = raw.trim()
    if (part === "mod") parsed.mod = true
    else if (part === "meta" || part === "cmd" || part === "command") parsed.meta = true
    else if (part === "ctrl" || part === "control") parsed.ctrl = true
    else if (part === "shift") parsed.shift = true
    else if (part === "alt" || part === "option") parsed.alt = true
    else parsed.key = KEY_ALIASES[part] ?? part
  }
  return parsed
}

/** Shifted symbols arrive as their own key on US layouts (`?` for Shift+/), so accept both. */
const SHIFTED: Record<string, string> = { "?": "/", "<": ",", ">": ".", ":": ";", "{": "[" }

function matchesHotkey(event: KeyboardEvent, hotkey: ParsedHotkey, apple = isApplePlatform()) {
  const wantMeta = hotkey.meta || (hotkey.mod && apple)
  const wantCtrl = hotkey.ctrl || (hotkey.mod && !apple)
  if (event.metaKey !== wantMeta || event.ctrlKey !== wantCtrl || event.altKey !== hotkey.alt)
    return false
  const key = event.key?.toLowerCase() ?? ""
  // Shift is implied by symbols like `?`, so only check it for letters, digits and named keys.
  const symbol = key.length === 1 && !/[a-z0-9]/.test(key)
  if (!symbol && event.shiftKey !== hotkey.shift) return false
  if (key === hotkey.key) return true
  if (SHIFTED[key] === hotkey.key && hotkey.shift) return true
  // Alt and Option remap letters on macOS (Option+K is "˚"), so fall back to the physical key.
  const code = event.code?.toLowerCase() ?? ""
  return code === `key${hotkey.key}` || code === `digit${hotkey.key}`
}

function isEditable(target: EventTarget | null) {
  const el = target as HTMLElement | null
  if (!el || typeof el.closest !== "function") return false
  if (el.isContentEditable) return true
  const tag = el.tagName
  if (tag === "TEXTAREA" || tag === "SELECT") return true
  if (tag !== "INPUT") return false
  const type = (el as HTMLInputElement).type
  return !["button", "checkbox", "radio", "range", "submit", "reset", "color", "file"].includes(
    type,
  )
}

/* -------------------------------------------------------------------------------------------------
 * useChatcnHotkeys
 * -----------------------------------------------------------------------------------------------*/

interface UseChatcnHotkeysOptions {
  /** Turn every binding off at once, for example while a dialog owns the keyboard. */
  enabled?: boolean
}

/**
 * Global keyboard shortcuts for app chrome. Handlers can change on every render without
 * re-binding. Never fires during IME composition, on auto-repeat for toggles, or for bare keys
 * while the user types in a field.
 *
 *   useChatcnHotkeys({
 *     "mod+k": () => setPaletteOpen((o) => !o),
 *     "mod+shift+o": newChat,
 *     "mod+/": () => setShortcutsOpen(true),
 *   })
 */
function useChatcnHotkeys(
  map: HotkeyMap,
  { enabled = true }: UseChatcnHotkeysOptions = {},
) {
  const mapRef = React.useRef(map)
  React.useEffect(() => {
    mapRef.current = map
  })
  const signature = Object.keys(map).join("|")

  React.useEffect(() => {
    if (!enabled) return
    const bindings = signature
      .split("|")
      .filter(Boolean)
      .map((combo) => ({ combo, parsed: combo.split(",").map(parseHotkey) }))
    const apple = isApplePlatform()
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing || event.keyCode === 229 || event.defaultPrevented) return
      for (const { combo, parsed } of bindings) {
        const entry = mapRef.current[combo]
        if (!entry) continue
        const { handler, ...options } = typeof entry === "function" ? { handler: entry } : entry
        if (options.enabled === false) continue
        const hit = parsed.find((p) => matchesHotkey(event, p, apple))
        if (!hit) continue
        const modified = hit.mod || hit.meta || hit.ctrl || hit.alt
        if (!modified && isEditable(event.target)) continue
        if (event.repeat && modified) {
          event.preventDefault()
          return
        }
        event.preventDefault()
        handler(event)
        return
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [enabled, signature])
}

export { useChatcnHotkeys }
