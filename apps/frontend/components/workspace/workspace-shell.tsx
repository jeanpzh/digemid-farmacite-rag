"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { ChatLayout } from "@/components/ui/chatcn/chat-layout";
import { SourcesPanel } from "@/components/workspace/sources-panel";
import { useWorkspace } from "@/components/workspace/workspace-provider";
import { WorkspaceSidebar } from "@/components/workspace/workspace-sidebar";

export function WorkspaceShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { activeCitation, closeSources, panelCitations, selectPanelCitation } = useWorkspace();
  const isChat = pathname === "/" || pathname?.startsWith("/chat");
  const hasPanel = Boolean(isChat && panelCitations.length > 0);

  return (
    <ChatLayout
      autoSaveId="digemid-chat-layout"
      defaultSidebarCollapsed
      fullHeight
      onPanelOpenChange={(open) => {
        if (!open) closeSources();
      }}
      panel={
        hasPanel ? (
          <SourcesPanel
            activeCitation={activeCitation}
            citations={panelCitations}
            onClose={closeSources}
            onSelect={selectPanelCitation}
          />
        ) : undefined
      }
      panelBackLabel="Volver al chat"
      panelDefaultSize={46}
      panelLabel="Fuentes consultadas"
      panelMaxSize={65}
      panelMinSize="340px"
      panelOpen={Boolean(isChat && activeCitation !== null)}
      sidebar={<WorkspaceSidebar />}
      skipLabel="Ir a la consulta"
      threadMinSize="380px"
    >
      {children}
    </ChatLayout>
  );
}
