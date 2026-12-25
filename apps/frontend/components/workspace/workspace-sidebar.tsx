"use client";

import {
  BarChart3Icon,
  FilesIcon,
  MessageSquareTextIcon,
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  PillIcon,
  PlusIcon,
  SettingsIcon,
  XIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";

import { BrandLogo } from "@/components/brand-logo";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/chatcn/dialog";
import { useWorkspace } from "@/components/workspace/workspace-provider";
import {
  toggleSourceOf,
  useChatcnShellLayout,
  useChatcnShellSidebarPlacement,
} from "@/hooks/use-chatcn-shell-layout";
import { cn } from "@/lib/utils";

const workspaceLinks = [
  { href: "/chat", label: "Consultas", icon: MessageSquareTextIcon },
  { href: "/medicines", label: "Fichas de medicamentos", icon: PillIcon },
  { href: "/sources", label: "Fuentes", icon: FilesIcon },
  { href: "/evals", label: "Evaluaciones RAGAS", icon: BarChart3Icon },
  { href: "/settings", label: "Configuración", icon: SettingsIcon },
] as const;

function SidebarBrandHeader({
  collapsed,
  isDrawer,
  onCloseDrawer,
  shell,
}: {
  collapsed: boolean;
  isDrawer: boolean;
  onCloseDrawer: () => void;
  shell: ReturnType<typeof useChatcnShellLayout>;
}) {
  return (
    <div
      className={cn(
        "flex h-15 shrink-0 items-center border-b border-sidebar-border",
        collapsed ? "justify-center px-2" : "justify-between gap-2 px-3.5",
      )}
    >
      <Link
        aria-label="Inicio DIGEMID"
        className="flex min-w-0 items-center gap-2.5 rounded-lg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sidebar-ring"
        href="/chat"
        onClick={onCloseDrawer}
      >
        <BrandLogo aria-hidden="true" className="size-8 shrink-0 rounded-lg" />
        {!collapsed ? (
          <div className="min-w-0">
            <p className="truncate text-xs font-semibold tracking-tight text-sidebar-foreground">
              DIGEMID
            </p>
            <p className="truncate text-[10px] text-sidebar-foreground/60">
              Asistente documental
            </p>
          </div>
        ) : null}
      </Link>

      {isDrawer ? (
        <button
          aria-label="Cerrar navegación"
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-sidebar-foreground/70 transition-colors hover:bg-sidebar-accent hover:text-sidebar-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sidebar-ring"
          onClick={(event) => shell?.setSidebarOpen(false, toggleSourceOf(event.nativeEvent))}
          type="button"
        >
          <XIcon aria-hidden="true" className="size-4" />
        </button>
      ) : !collapsed && shell ? (
        <button
          aria-controls={shell.sidebarId}
          aria-expanded
          aria-label="Colapsar barra lateral (Ctrl+B)"
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-sidebar-foreground/65 transition-colors hover:bg-sidebar-accent hover:text-sidebar-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sidebar-ring"
          onClick={(event) => shell.toggleSidebar(toggleSourceOf(event.nativeEvent))}
          title="Colapsar barra lateral (⌘/Ctrl+B)"
          type="button"
        >
          <PanelLeftCloseIcon aria-hidden="true" className="size-4" />
        </button>
      ) : null}
    </div>
  );
}

export function WorkspaceSidebar() {
  const { startNewConversation } = useWorkspace();
  const shell = useChatcnShellLayout();
  const placement = useChatcnShellSidebarPlacement();
  const pathname = usePathname();
  const router = useRouter();
  const [confirmNewConversation, setConfirmNewConversation] = useState(false);

  const isDrawer = placement === "drawer";
  const collapsed = !isDrawer && Boolean(shell?.sidebarCollapsed);
  const isChat = pathname?.startsWith("/chat");

  function closeDrawerIfOpen() {
    if (isDrawer) shell?.setSidebarOpen(false, "pointer");
  }

  function resetConversation() {
    startNewConversation();
    setConfirmNewConversation(false);
    closeDrawerIfOpen();
    if (!isChat) router.push("/chat");
  }

  return (
    <>
      <aside
        aria-label="Navegación del espacio de trabajo"
        className={cn(
          "flex h-full min-h-0 shrink-0 flex-col border-sidebar-border bg-sidebar text-sidebar-foreground",
          isDrawer
            ? "w-full"
            : cn(
                "border-r",
                collapsed ? "w-16" : "w-56",
                shell?.instant ? "transition-none" : "transition-[width] duration-200 ease-out",
              ),
        )}
        data-collapsed={collapsed ? "" : undefined}
        id={shell?.sidebarId}
      >
        <SidebarBrandHeader
          collapsed={collapsed}
          isDrawer={isDrawer}
          onCloseDrawer={closeDrawerIfOpen}
          shell={shell}
        />

        <div className={cn("flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto py-3.5", collapsed ? "items-center px-2" : "px-3")}>
          <Button
            aria-label="Nueva conversación"
            className={cn(
              "shrink-0 rounded-xl bg-brand-accent text-brand-accent-foreground shadow-sm hover:bg-brand-accent/90 hover:text-brand-accent-foreground",
              collapsed ? "size-10 p-0" : "h-9 w-full justify-start gap-2 px-3 text-xs font-medium",
            )}
            onClick={() => setConfirmNewConversation(true)}
            title="Nueva conversación"
            type="button"
          >
            <PlusIcon aria-hidden="true" className="size-4 shrink-0" />
            {!collapsed ? <span className="truncate">Nueva conversación</span> : null}
          </Button>

          <nav aria-label="Navegación principal" className={cn("flex flex-col gap-1", collapsed ? "items-center" : "w-full")}>
            {workspaceLinks.map(({ href, label, icon: Icon }) => {
              const isActive = pathname === href || pathname?.startsWith(`${href}/`);

              return (
                <Link
                  aria-current={isActive ? "page" : undefined}
                  aria-label={collapsed ? label : undefined}
                  className={cn(
                    "flex shrink-0 items-center rounded-xl transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sidebar-ring",
                    collapsed ? "size-10 justify-center" : "h-9 w-full gap-2.5 px-2.5 text-[13px] font-medium",
                    isActive
                      ? "bg-sidebar-accent text-sidebar-foreground ring-1 ring-sidebar-border"
                      : "text-sidebar-foreground/70 hover:bg-sidebar-accent/70 hover:text-sidebar-foreground",
                  )}
                  href={href}
                  key={href}
                  onClick={closeDrawerIfOpen}
                  title={collapsed ? label : undefined}
                >
                  <Icon aria-hidden="true" className="size-4 shrink-0" />
                  {!collapsed ? <span className="truncate">{label}</span> : null}
                </Link>
              );
            })}
          </nav>
        </div>

        <div
          className={cn(
            "flex shrink-0 items-center border-t border-sidebar-border py-3",
            collapsed ? "flex-col gap-2 px-2" : "justify-between px-3",
          )}
        >
          <ThemeToggle />
          {collapsed && shell ? (
            <button
              aria-controls={shell.sidebarId}
              aria-expanded={false}
              aria-label="Expandir barra lateral (Ctrl+B)"
              className="inline-flex size-9 items-center justify-center rounded-lg text-sidebar-foreground/65 transition-colors hover:bg-sidebar-accent hover:text-sidebar-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sidebar-ring"
              onClick={(event) => shell.toggleSidebar(toggleSourceOf(event.nativeEvent))}
              title="Expandir barra lateral (⌘/Ctrl+B)"
              type="button"
            >
              <PanelLeftOpenIcon aria-hidden="true" className="size-4" />
            </button>
          ) : null}
        </div>
      </aside>

      <Dialog open={confirmNewConversation} onOpenChange={setConfirmNewConversation}>
        <DialogContent showClose={false}>
          <DialogHeader>
            <DialogTitle>¿Iniciar una nueva conversación?</DialogTitle>
            <DialogDescription>
              Se borrará la conversación actual y sus fuentes consultadas.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button onClick={() => setConfirmNewConversation(false)} variant="outline">
              Cancelar
            </Button>
            <Button
              className="bg-brand-accent text-brand-accent-foreground hover:bg-brand-accent/90"
              onClick={resetConversation}
            >
              Nueva conversación
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
