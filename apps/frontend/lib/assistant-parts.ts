import type { ChatMessage } from "@/components/workspace/workspace-provider";
import type {
  Citation,
  ComparisonReady,
  SafetyTriage,
  TurnMetrics,
} from "@/lib/validation/rag-stream";

type TextPart = Extract<ChatMessage["parts"][number], { type: "text" }>;

export function getAssistantText(parts: ChatMessage["parts"]) {
  return parts
    .filter((part): part is TextPart => part.type === "text")
    .map((part) => part.text)
    .join("");
}

export function getAssistantCitations(parts: ChatMessage["parts"]) {
  const citations = new Map<string, Citation>();
  for (const part of parts) {
    if (part.type !== "data-citation") {
      continue;
    }
    citations.set(part.data.label, part.data);
  }
  return [...citations.values()];
}

export function getAssistantMetrics(parts: ChatMessage["parts"]): TurnMetrics | null {
  return parts.findLast((part) => part.type === "data-metrics")?.data ?? null;
}

export function getAssistantSafety(parts: ChatMessage["parts"]): SafetyTriage | null {
  return parts.findLast((part) => part.type === "data-safety")?.data ?? null;
}

export function getAssistantComparison(parts: ChatMessage["parts"]): ComparisonReady | null {
  return parts.findLast((part) => part.type === "data-comparison")?.data ?? null;
}
