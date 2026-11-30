"use client";

import { useChat } from "@ai-sdk/react";
import { DefaultChatTransport } from "ai";
import type { UIMessage } from "ai";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";

import { useRagasDefault } from "@/hooks/use-ragas-default";
import {
  ragDataPartSchemas,
  type Citation,
  type RagDataParts,
  type RetrievalStatus,
} from "@/lib/validation/rag-stream";

export type ChatMetadata = { status?: string };

export type ChatMessage = UIMessage<ChatMetadata, RagDataParts>;

export type ResponseLanguage = "es" | "quz";
export type ReadingLevel = "standard" | "plain";

export type SelectedCitation = { citationId: string; messageId: string };

type WorkspaceContextValue = {
  conversationId: string;
  messages: ChatMessage[];
  citations: Citation[];
  selectedCitation: SelectedCitation | null;
  panelCitations: Citation[];
  activeCitation: Citation | null;
  selectCitation: (citation: Citation, citations: Citation[], messageId: string) => void;
  selectPanelCitation: (citation: Citation) => void;
  closeSources: () => void;
  retrievalStatus: RetrievalStatus | null;
  status: "submitted" | "streaming" | "ready" | "error";
  error?: Error;
  isLoading: boolean;
  ragasEnabled: boolean;
  setRagasEnabled: (enabled: boolean) => void;
  language: ResponseLanguage;
  setLanguage: (language: ResponseLanguage) => void;
  readingLevel: ReadingLevel;
  setReadingLevel: (level: ReadingLevel) => void;
  input: string;
  setInput: Dispatch<SetStateAction<string>>;
  submitQuestion: (question: string) => void;
  startNewConversation: () => void;
  stop: () => void;
};

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

const transport = new DefaultChatTransport<ChatMessage>({
  api: "/api/v1/chat",
  prepareSendMessagesRequest({ messages, body }) {
    return {
      body: {
        ...body,
        messages: messages
          .slice(-7)
          .map(({ id, role, parts }) => ({
            id,
            role,
            parts: parts.flatMap((part) =>
              part.type === "text" ? [{ text: part.text, type: "text" }] : [],
            ),
          }))
          .filter((message) => message.parts.length > 0),
      },
    };
  },
});

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [conversationId, setConversationId] = useState(() =>
    crypto.randomUUID(),
  );
  const [input, setInput] = useState("");
  const [language, setLanguage] = useState<ResponseLanguage>("es");
  const [readingLevel, setReadingLevel] = useState<ReadingLevel>("standard");
  const ragasDefault = useRagasDefault();
  const [ragasOverride, setRagasOverride] = useState<boolean | null>(null);
  const ragasEnabled = ragasOverride ?? ragasDefault;
  const [retrievalStatus, setRetrievalStatus] =
    useState<RetrievalStatus | null>(null);
  const [selectedCitation, setSelectedCitation] = useState<SelectedCitation | null>(null);
  const [panelCitations, setPanelCitations] = useState<Citation[]>([]);
  const citationTriggerRef = useRef<string | null>(null);

  const { messages, sendMessage, setMessages, stop, status, error } =
    useChat<ChatMessage>({
      transport,
      throttle: 50,
      dataPartSchemas: ragDataPartSchemas as never,
      onData(dataPart) {
        if (dataPart.type === "data-status") {
          setRetrievalStatus(dataPart.data);
        }
      },
      onError() {
        setRetrievalStatus(null);
      },
    });

  const isLoading = status === "streaming" || status === "submitted";
  const citations = useMemo(() => getCitations(messages), [messages]);
  const visiblePanelCitations = useMemo(
    () => (messages.length === 0 ? [] : panelCitations),
    [messages.length, panelCitations],
  );
  const activeCitation = useMemo(
    () =>
      selectedCitation
        ? visiblePanelCitations.find((c) => c.id === selectedCitation.citationId) ?? null
        : null,
    [selectedCitation, visiblePanelCitations],
  );

  useEffect(() => {
    if (!isLoading) return;
    const warnBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warnBeforeUnload);
    return () => window.removeEventListener("beforeunload", warnBeforeUnload);
  }, [isLoading]);

  const selectCitation = useCallback(
    (citation: Citation, nextCitations: Citation[], messageId: string) => {
      citationTriggerRef.current = citation.id;
      setPanelCitations(nextCitations);
      setSelectedCitation({ citationId: citation.id, messageId });
    },
    [],
  );

  const selectPanelCitation = useCallback((citation: Citation) => {
    citationTriggerRef.current = citation.id;
    setSelectedCitation((prev) => (prev ? { ...prev, citationId: citation.id } : prev));
  }, []);

  const closeSources = useCallback(() => {
    setSelectedCitation(null);
    setPanelCitations([]);
    window.requestAnimationFrame(() => {
      const id = citationTriggerRef.current;
      if (id) {
        document.querySelector<HTMLButtonElement>(`[data-citation-id="${CSS.escape(id)}"]`)?.focus();
      }
    });
  }, []);

  const submitQuestion = useCallback(
    (question: string) => {
      const trimmedQuestion = question.trim();
      if (!trimmedQuestion || isLoading) {
        return;
      }

      setRagasOverride((current) => current ?? ragasDefault);
      setRetrievalStatus(null);
      sendMessage(
        { text: trimmedQuestion },
        { body: { requestId: crypto.randomUUID(), language, readingLevel } },
      );
      setInput("");
    },
    [isLoading, language, ragasDefault, readingLevel, sendMessage],
  );

  const startNewConversation = useCallback(() => {
    if (isLoading) {
      stop();
    }
    setMessages([]);
    setConversationId(crypto.randomUUID());
    setRagasOverride(null);
    setRetrievalStatus(null);
    setSelectedCitation(null);
    setPanelCitations([]);
    setInput("");
  }, [isLoading, setMessages, stop]);

  const stopConversation = useCallback(() => {
    stop();
    setRetrievalStatus(null);
  }, [stop]);

  const contextValue = useMemo<WorkspaceContextValue>(
    () => ({
      conversationId,
      messages,
      citations,
      selectedCitation,
      panelCitations: visiblePanelCitations,
      activeCitation,
      selectCitation,
      selectPanelCitation,
      closeSources,
      retrievalStatus,
      status,
      error,
      isLoading,
      ragasEnabled,
      setRagasEnabled: setRagasOverride,
      language,
      setLanguage,
      readingLevel,
      setReadingLevel,
      input,
      setInput,
      submitQuestion,
      startNewConversation,
      stop: stopConversation,
    }),
    [
      activeCitation,
      citations,
      closeSources,
      conversationId,
      error,
      input,
      isLoading,
      language,
      messages,
      ragasEnabled,
      readingLevel,
      retrievalStatus,
      selectCitation,
      selectPanelCitation,
      selectedCitation,
      startNewConversation,
      status,
      stopConversation,
      submitQuestion,
      visiblePanelCitations,
    ],
  );

  return (
    <WorkspaceContext.Provider value={contextValue}>
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace() {
  const context = useContext(WorkspaceContext);
  if (!context) {
    throw new Error("useWorkspace must be used within WorkspaceProvider");
  }
  return context;
}

function getCitations(messages: ChatMessage[]) {
  const citations = new Map<string, Citation>();
  for (const message of messages) {
    for (const part of message.parts) {
      if (part.type === "data-citation") {
        citations.set(part.data.id, part.data);
      }
    }
  }
  return [...citations.values()];
}
