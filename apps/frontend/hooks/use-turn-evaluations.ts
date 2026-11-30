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
      return messages[i].parts
        .filter((part) => part.type === "text")
        .map((part) => part.text)
        .join("")
        .trim();
    }
  }
  return "";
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
        const controller = new AbortController();
        controllersRef.current.add(controller);
        setCitationVerifications((prev) => ({ ...prev, [msg.id]: { status: "loading" } }));
        verifyTurnCitations({ question, answer, citations }, controller.signal)
          .then((data) => {
            if (!controller.signal.aborted) {
              setCitationVerifications((prev) => ({ ...prev, [msg.id]: { status: "ready", data } }));
            }
          })
          .catch(() => {
            if (!controller.signal.aborted) {
              setCitationVerifications((prev) => ({
                ...prev,
                [msg.id]: { status: "error", message: "No se pudo verificar las citas automáticamente" },
              }));
            }
          })
          .finally(() => {
            controllersRef.current.delete(controller);
          });
      }

      if (ragasEnabled && !evaluatedIds.current.has(msg.id)) {
        evaluatedIds.current.add(msg.id);
        const controller = new AbortController();
        controllersRef.current.add(controller);
        setTurnEvaluations((prev) => ({ ...prev, [msg.id]: { status: "loading" } }));
        evaluateTurnRagas({ question, answer, citations }, controller.signal)
          .then((data) => {
            if (!controller.signal.aborted) {
              setTurnEvaluations((prev) => ({ ...prev, [msg.id]: { status: "ready", data } }));
            }
          })
          .catch(() => {
            if (!controller.signal.aborted) {
              setTurnEvaluations((prev) => ({
                ...prev,
                [msg.id]: { status: "error", message: "No se pudo evaluar con RAGAS" },
              }));
            }
          })
          .finally(() => {
            controllersRef.current.delete(controller);
          });
      }
    });
  }, [isLoading, messages, ragasEnabled]);

  return { citationVerifications, turnEvaluations };
}
