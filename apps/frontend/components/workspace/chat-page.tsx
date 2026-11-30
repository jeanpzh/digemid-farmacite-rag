"use client";

import { PanelRightCloseIcon, SparklesIcon } from "lucide-react";

import { ChatComposer } from "@/components/workspace/chat-composer";
import { ChatMessageList } from "@/components/workspace/chat-message-list";
import { ChatWelcome } from "@/components/workspace/chat-welcome";
import { MobileSidebarTrigger } from "@/components/workspace/mobile-sidebar-trigger";
import { useWorkspace } from "@/components/workspace/workspace-provider";
import { findPriorQuestion, useTurnEvaluations } from "@/hooks/use-turn-evaluations";
import { useVoiceStatus } from "@/hooks/use-voice-status";
import { cn } from "@/lib/utils";
import type { VoiceStatus } from "@/lib/voice-audio";
import { getConsultationTitle } from "@/lib/workspace-view-model";

export function ChatPage() {
  const { conversationId } = useWorkspace();
  return <ConversationPage key={conversationId} />;
}

function focusMessageInput(promptLength: number) {
  window.requestAnimationFrame(() => {
    const textarea = document.querySelector<HTMLTextAreaElement>('textarea[name="message"]');
    if (textarea) {
      textarea.focus();
      textarea.setSelectionRange(promptLength, promptLength);
    }
  });
}

function ChatHeader({
  hasActiveCitation,
  onCloseSources,
  onToggleRagas,
  ragasEnabled,
  title,
}: {
  hasActiveCitation: boolean;
  onCloseSources: () => void;
  onToggleRagas: () => void;
  ragasEnabled: boolean;
  title: string;
}) {
  return (
    <header className="flex h-15 shrink-0 items-center justify-between gap-3 border-b border-border bg-card/65 px-4 md:px-7">
      <div className="flex min-w-0 items-center gap-2.5 text-sm">
        <MobileSidebarTrigger />
        <span className="hidden shrink-0 font-medium text-muted-foreground sm:inline">Consultas</span>
        <span aria-hidden="true" className="hidden text-border sm:inline">/</span>
        <h1 className="truncate font-semibold tracking-[-0.02em] text-foreground">{title}</h1>
      </div>
      <div className="flex shrink-0 items-center gap-2.5">
        <button
          aria-pressed={ragasEnabled}
          className={cn("inline-flex min-h-9 items-center gap-2 rounded-lg border px-3 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent", ragasEnabled ? "border-foreground bg-foreground text-background" : "border-border bg-card text-foreground hover:bg-muted")}
          onClick={onToggleRagas}
          title="Activar evaluación RAGAS en vivo (fidelidad y relevancia)"
          type="button"
        >
          <SparklesIcon className="size-3.5" aria-hidden="true" />
          <span>RAGAS {ragasEnabled ? "ON" : "OFF"}</span>
        </button>
        {hasActiveCitation ? (
          <button className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground transition-colors hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-accent" onClick={onCloseSources} type="button">
            <PanelRightCloseIcon className="size-4" aria-hidden="true" />
            <span className="hidden sm:inline">Colapsar evidencia</span>
          </button>
        ) : null}
      </div>
    </header>
  );
}

function ChatConversationBody({
  lastUserQuestion,
  onApplySuggestion,
  voice,
}: {
  lastUserQuestion: string;
  onApplySuggestion: (prompt: string) => void;
  voice: VoiceStatus | null;
}) {
  const {
    error,
    isLoading,
    messages,
    ragasEnabled,
    retrievalStatus,
    selectCitation,
    selectedCitation,
    submitQuestion,
  } = useWorkspace();
  const { citationVerifications, turnEvaluations } = useTurnEvaluations(messages, isLoading, ragasEnabled);

  if (messages.length === 0) {
    return (
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <ChatWelcome
          composer={<ChatComposer variant="inline" voice={voice} />}
          onSelectSuggestion={onApplySuggestion}
        />
      </div>
    );
  }

  return (
    <>
      <div className="min-h-0 flex-1 overflow-hidden">
        <ChatMessageList
          activeCitationId={selectedCitation?.citationId ?? null}
          activeMessageId={selectedCitation?.messageId ?? null}
          citationVerifications={citationVerifications}
          error={error ? "No pudimos completar la consulta. Inténtelo nuevamente." : undefined}
          isLoading={isLoading}
          messages={messages}
          onCitationClick={selectCitation}
          onRetry={lastUserQuestion ? () => submitQuestion(lastUserQuestion) : undefined}
          retrievalStatus={retrievalStatus}
          turnEvaluations={turnEvaluations}
          voiceEnabled={voice?.enabled ?? false}
        />
        {isLoading ? (
          <div className="pointer-events-none h-0 overflow-visible text-center text-[11px] text-muted-foreground">
            <span className="inline-flex items-center gap-2 rounded-full bg-background px-3 py-1 ring-1 ring-foreground/8">
              <span className="size-1.5 animate-pulse rounded-full bg-secondary-foreground" />Preparando respuesta
            </span>
          </div>
        ) : null}
      </div>
      <ChatComposer voice={voice} />
    </>
  );
}

function ConversationPage() {
  const { activeCitation, closeSources, messages, ragasEnabled, setInput, setRagasEnabled } = useWorkspace();
  const voice = useVoiceStatus();
  const lastUserQuestion = findPriorQuestion(messages, messages.length);

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col overflow-hidden bg-background">
      <ChatHeader
        hasActiveCitation={activeCitation !== null}
        onCloseSources={closeSources}
        onToggleRagas={() => setRagasEnabled(!ragasEnabled)}
        ragasEnabled={ragasEnabled}
        title={getConsultationTitle(lastUserQuestion)}
      />
      <section aria-label="Consulta" className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        <ChatConversationBody
          lastUserQuestion={lastUserQuestion}
          onApplySuggestion={(prompt) => {
            setInput(prompt);
            focusMessageInput(prompt.length);
          }}
          voice={voice}
        />
      </section>
    </div>
  );
}
