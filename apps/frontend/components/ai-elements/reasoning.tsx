"use client";

import { cn } from "@/lib/utils";
import { BrainIcon } from "lucide-react";
import { createContext, memo, useContext, useMemo, type HTMLAttributes, type ReactNode } from "react";

const ReasoningContext = createContext({ isStreaming: false });

export type ReasoningProps = HTMLAttributes<HTMLDivElement> & {
  isStreaming?: boolean;
  defaultOpen?: boolean;
};

export const Reasoning = memo(
  ({ className, isStreaming = false, children, ...props }: ReasoningProps) => {
    const value = useMemo(() => ({ isStreaming }), [isStreaming]);
    return (
      <ReasoningContext.Provider value={value}>
        <div className={cn("not-prose mb-4", className)} {...props}>
          {children}
        </div>
      </ReasoningContext.Provider>
    );
  },
);
Reasoning.displayName = "Reasoning";

export type ReasoningTriggerProps = HTMLAttributes<HTMLDivElement> & {
  getThinkingMessage?: (isStreaming: boolean) => ReactNode;
};

export const ReasoningTrigger = memo(
  ({ className, children, getThinkingMessage, ...props }: ReasoningTriggerProps) => {
    const { isStreaming } = useContext(ReasoningContext);
    return (
      <div
        className={cn("flex w-full items-center gap-2 text-muted-foreground text-sm", className)}
        {...props}
      >
        <BrainIcon className={cn("size-4", isStreaming && "animate-pulse")} aria-hidden="true" />
        <span>
          {children ?? (getThinkingMessage ? getThinkingMessage(isStreaming) : isStreaming ? "Pensando..." : "Listo")}
        </span>
      </div>
    );
  },
);
ReasoningTrigger.displayName = "ReasoningTrigger";
