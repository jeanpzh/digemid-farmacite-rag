"use client";

import { useEffect, useRef, useState } from "react";

import type { ChatMessage } from "@/components/workspace/workspace-provider";
import { getAssistantCitations, getAssistantText } from "@/lib/assistant-parts";
import { evaluateTurnRagas, verifyTurnCitations } from "@/lib/turn-evaluations";
import type { CitationVerificationState } from "@/lib/validation/citation-verification";
import type { TurnEvalState } from "@/lib/validation/ragas";

export function findPriorQuestion(messages: ChatMessage[], index: number): string {
  for (let i = index - 1; i >= 0; i -= 1) {
    if (messages[i].role === "user") {
      return getAssistantText(messages[i].parts).trim();
    }
  }
  return "";
}

type TurnState<T> =
  | { status: "loading" }
  | { status: "ready"; data: T }
  | { status: "error"; message: string };

async function runTurnRequest<T>(
  id: string,
  controllers: Set<AbortController>,
  setState: (update: (prev: Record<string, TurnState<T>>) => Record<string, TurnState<T>>) => void,
  request: (signal: AbortSignal) => Promise<T>,
  message: string,
) {
  const controller = new AbortController();
  controllers.add(controller);
  const set = (state: TurnState<T>) => {
    if (!controller.signal.aborted) setState((prev) => ({ ...prev, [id]: state }));
  };
  set({ status: "loading" });
  try {
    const data = await request(controller.signal);
    set({ status: "ready", data });
  } catch {
    set({ status: "error", message });
  } finally {
    controllers.delete(controller);
  }
}

export function useTurnEvaluations(
  messages: ChatMessage[],
  isLoading: boolean,
  ragasEnabled: boolean,
) {
  const [turnEvaluations, setTurnEvaluations] = useState<Record<string, TurnEvalState>>({});
  const [citationVerifications, setCitationVerifications] = useState<
    Record<string, CitationVerificationState>
  >({});
  const evaluatedIds = useRef<Set<string>>(new Set());
  const verifiedIds = useRef<Set<string>>(new Set());
  const controllersRef = useRef<Set<AbortController>>(new Set());

  useEffect(() => {
    const controllers = controllersRef.current;
    return () => {
      for (const controller of controllers) {
        controller.abort();
      }
      controllers.clear();
    };
  }, []);

  useEffect(() => {
    if (isLoading) return;

    messages.forEach((msg, index) => {
      if (msg.role !== "assistant" || msg.parts.some((p) => p.type === "text" && p.state === "streaming")) {
        return;
      }
      const answer = getAssistantText(msg.parts).trim();
      const citations = getAssistantCitations(msg.parts);
      if (!answer || citations.length === 0) return;
      const question = findPriorQuestion(messages, index);
      if (!question) return;

      if (!verifiedIds.current.has(msg.id)) {
        verifiedIds.current.add(msg.id);
        void runTurnRequest(
          msg.id,
          controllersRef.current,
          setCitationVerifications,
          (signal) => verifyTurnCitations({ question, answer, citations }, signal),
          "No se pudo verificar las citas automáticamente",
        );
      }

      if (ragasEnabled && !evaluatedIds.current.has(msg.id)) {
        evaluatedIds.current.add(msg.id);
        void runTurnRequest(
          msg.id,
          controllersRef.current,
          setTurnEvaluations,
          (signal) => evaluateTurnRagas({ question, answer, citations }, signal),
          "No se pudo evaluar con RAGAS",
        );
      }
    });
  }, [isLoading, messages, ragasEnabled]);

  return { citationVerifications, turnEvaluations };
}
