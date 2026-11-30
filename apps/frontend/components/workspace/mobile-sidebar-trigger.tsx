"use client";

import { PanelLeftIcon } from "lucide-react";

import { toggleSourceOf, useChatcnShellLayout } from "@/hooks/use-chatcn-shell-layout";
import { cn } from "@/lib/utils";

export function MobileSidebarTrigger({ className }: { className?: string }) {
  const shell = useChatcnShellLayout();
  if (!shell?.mobile) return null;

  return (
    <button
      aria-controls={shell.sidebarId}
      aria-expanded={shell.sidebarOpen}
      aria-label="Abrir navegación"
      className={cn(
        "chatcn-focus inline-flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-foreground transition-colors hover:bg-muted",
        className,
      )}
      onClick={(event) => shell.toggleSidebar(toggleSourceOf(event.nativeEvent))}
      type="button"
    >
      <PanelLeftIcon aria-hidden="true" className="size-4" />
    </button>
  );
}
