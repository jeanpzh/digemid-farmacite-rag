import type { ChatMessage } from "@/components/workspace/workspace-provider";
import type {
  Citation,
  ComparisonReady,
  SafetyTriage,
  TurnMetrics,
} from "@/lib/validation/rag-stream";

type TextPart = Extract<ChatMessage["parts"][number], { type: "text" }>;
type CitationPartData = Extract<
  ChatMessage["parts"][number],
  { type: "data-citation" }
>;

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
    const citationPart: CitationPartData = part;
    citations.set(citationPart.data.label, citationPart.data);
  }
  return [...citations.values()];
}

export function getAssistantMetrics(
  parts: ChatMessage["parts"],
): TurnMetrics | null {
  for (let index = parts.length - 1; index >= 0; index -= 1) {
    const part = parts[index];
    if (part.type === "data-metrics") {
      return part.data;
    }
  }
  return null;
}

export function getAssistantSafety(
  parts: ChatMessage["parts"],
): SafetyTriage | null {
  for (let index = parts.length - 1; index >= 0; index -= 1) {
    const part = parts[index];
    if (part.type === "data-safety") {
      return part.data;
    }
  }
  return null;
}

export function getAssistantComparison(
  parts: ChatMessage["parts"],
): ComparisonReady | null {
  for (let index = parts.length - 1; index >= 0; index -= 1) {
    const part = parts[index];
    if (part.type === "data-comparison") {
      return part.data;
    }
  }
  return null;
}
