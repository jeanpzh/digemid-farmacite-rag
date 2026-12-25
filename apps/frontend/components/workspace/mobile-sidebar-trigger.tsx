"use client";

import { PanelLeftIcon } from "lucide-react";

import { toggleSourceOf, useChatcnShellLayout } from "@/hooks/use-chatcn-shell-layout";

export function MobileSidebarTrigger() {
  const shell = useChatcnShellLayout();
  if (!shell?.mobile) return null;

  return (
    <button
      aria-controls={shell.sidebarId}
      aria-expanded={shell.sidebarOpen}
      aria-label="Abrir navegación"
      className="chatcn-focus inline-flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-foreground transition-colors hover:bg-muted"
      onClick={(event) => shell.toggleSidebar(toggleSourceOf(event.nativeEvent))}
      type="button"
    >
      <PanelLeftIcon aria-hidden="true" className="size-4" />
    </button>
  );
}
