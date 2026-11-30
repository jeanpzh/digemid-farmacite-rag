"use client";

import {
  CpuIcon,
  FlaskConicalIcon,
  MonitorIcon,
  MoonIcon,
  RefreshCwIcon,
  SlidersHorizontalIcon,
  SunIcon,
} from "lucide-react";
import { useTheme } from "next-themes";
import { useEffect, useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import {
  SettingsGroup,
  SettingsNav,
  SettingsNavItem,
  SettingsNavSeparator,
  SettingsPane,
  SettingsPanel,
  SettingsRow,
  SettingsSegmented,
  SettingsSwitch,
  type SettingsSegmentedOption,
} from "@/components/ui/chatcn/settings-panel";
import { MobileSidebarTrigger } from "@/components/workspace/mobile-sidebar-trigger";
import { PipelineTest } from "@/components/workspace/pipeline-test";
import { setRagasDefault, useRagasDefault } from "@/hooks/use-ragas-default";
import { pipelineSchema, type Pipeline } from "@/lib/validation/pipeline";

const THEME_OPTIONS: SettingsSegmentedOption[] = [
  { value: "system", label: "Sistema", icon: <MonitorIcon /> },
  { value: "light", label: "Claro", icon: <SunIcon /> },
  { value: "dark", label: "Oscuro", icon: <MoonIcon /> },
];

const MODEL_LABELS = {
  answer: "Modelo de respuesta",
  router: "Enrutador de consultas",
  embeddings: "Modelo de embeddings",
  judge: "Juez RAGAS",
  reranker: "Reranker",
  parser: "Parser PDF",
} as const;

const RETRIEVAL_MODE_LABELS: Record<string, string> = {
  vector: "Vectorial",
  hybrid: "Híbrido (RRF)",
  hybrid_rerank: "Híbrido + Rerank",
};

const PROVIDER_LABELS: Record<string, string> = {
  bedrock: "Amazon Bedrock",
  groq: "Groq",
  ollama: "Ollama",
};

const formatNumber = new Intl.NumberFormat("es-PE", { maximumFractionDigits: 6 });
const subscribeToNothing = () => () => {};

type PipelineState =
  | { status: "loading" }
  | { status: "error" }
  | { status: "ready"; pipeline: Pipeline };

function countConfiguredModels(pipeline: Pipeline): number {
  return Object.keys(MODEL_LABELS).filter((key) => Boolean(pipeline[key as keyof typeof MODEL_LABELS])).length;
}

function PipelinePaneContent({
  onRetry,
  pipelineState,
}: {
  onRetry: () => void;
  pipelineState: PipelineState;
}) {
  if (pipelineState.status === "loading") {
    return (
      <p className="text-sm text-muted-foreground" role="status">
        Cargando configuración del servicio…
      </p>
    );
  }

  if (pipelineState.status === "error") {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card p-3.5">
        <p className="text-sm text-muted-foreground" role="alert">
          No se pudo cargar el pipeline activo.
        </p>
        <Button onClick={onRetry} size="sm" type="button" variant="outline">
          Reintentar
        </Button>
      </div>
    );
  }

  const { pipeline } = pipelineState;
  const { retrieval } = pipeline;
  const retrievalRows = [
    ["Modo de recuperación", "Estrategia usada para seleccionar fragmentos DIGEMID.", RETRIEVAL_MODE_LABELS[retrieval.retrieval_mode] ?? retrieval.retrieval_mode],
    ["Distancia máxima", "Umbral máximo de distancia semántica aceptado.", formatNumber.format(retrieval.max_distance)],
    ["Resultados mínimos", "Cantidad mínima de fragmentos enviados al generador.", formatNumber.format(retrieval.min_results)],
    ["Consultas de expansión", "Límite de reformulaciones paralelas por consulta.", formatNumber.format(retrieval.expansion_max_queries)],
  ] as const;

  return (
    <>
      <SettingsGroup
        description="Modelos activos en el servicio en ejecución."
        title="Modelos"
      >
        {Object.entries(MODEL_LABELS).map(([key, label]) => {
          const entry = pipeline[key as keyof typeof MODEL_LABELS];
          if (!entry) return null;
          return (
            <SettingsRow
              description={PROVIDER_LABELS[entry.provider] ?? entry.provider}
              key={key}
              label={label}
            >
              <code className="max-w-full wrap-anywhere rounded-md border border-border bg-muted/50 px-2 py-1 font-mono text-xs text-foreground">
                {entry.model}
              </code>
            </SettingsRow>
          );
        })}
      </SettingsGroup>

      <SettingsGroup
        description="Parámetros actuales de recuperación híbrida y expansión."
        title="Recuperación"
      >
        {retrievalRows.map(([label, description, value]) => (
          <SettingsRow description={description} key={label} label={label}>
            <span className="font-mono text-xs font-medium text-foreground tabular-nums">
              {value}
            </span>
          </SettingsRow>
        ))}
      </SettingsGroup>
    </>
  );
}

function PipelineNavFooter({ pipelineState }: { pipelineState: PipelineState }) {
  const dotClass =
    pipelineState.status === "ready"
      ? "bg-emerald-500"
      : pipelineState.status === "error"
        ? "bg-rose-500"
        : "bg-amber-500 animate-pulse";
  const statusLabel =
    pipelineState.status === "ready"
      ? PROVIDER_LABELS[pipelineState.pipeline.answer.provider] ?? pipelineState.pipeline.answer.provider
      : pipelineState.status === "error"
        ? "Backend sin conexión"
        : "Conectando…";

  return (
    <div className="flex items-center gap-2 rounded-chatcn-md border border-chatcn-border bg-chatcn-card/70 px-2.5 py-2 text-xs text-chatcn-fg-muted">
      <span aria-hidden="true" className={`size-2 shrink-0 rounded-full ${dotClass}`} />
      <span className="truncate">{statusLabel}</span>
    </div>
  );
}

export function SettingsPage() {
  const { theme, setTheme } = useTheme();
  const isMounted = useSyncExternalStore(subscribeToNothing, () => true, () => false);
  const ragasDefault = useRagasDefault();
  const [pipelineState, setPipelineState] = useState<PipelineState>({ status: "loading" });
  const [requestVersion, setRequestVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();

    async function loadPipeline() {
      try {
        const response = await fetch("/api/v1/configuration/pipeline", {
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const pipeline = pipelineSchema.parse(await response.json());
        if (!cancelled) setPipelineState({ status: "ready", pipeline });
      } catch {
        if (!cancelled) setPipelineState({ status: "error" });
      }
    }

    void loadPipeline();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [requestVersion]);

  function reloadPipeline() {
    setPipelineState({ status: "loading" });
    setRequestVersion((current) => current + 1);
  }

  const activeTheme = isMounted ? theme ?? "system" : "system";
  const modelCount = pipelineState.status === "ready" ? countConfiguredModels(pipelineState.pipeline) : undefined;

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col overflow-hidden bg-background">
      <SettingsPanel className="min-h-0 flex-1" defaultValue="general">
        <SettingsNav
          footer={<PipelineNavFooter pipelineState={pipelineState} />}
          label="Secciones de configuración"
          title={
            <span className="inline-flex items-center gap-2.5">
              <MobileSidebarTrigger />
              <span>Configuración</span>
            </span>
          }
        >
          <SettingsNavItem icon={<SlidersHorizontalIcon />} value="general">
            General
          </SettingsNavItem>
          <SettingsNavSeparator />
          <SettingsNavItem icon={<CpuIcon />} meta={modelCount} value="pipeline">
            Pipeline activo
          </SettingsNavItem>
          <SettingsNavItem
            disabled={pipelineState.status !== "ready"}
            icon={<FlaskConicalIcon />}
            value="trial"
          >
            Modo de prueba
          </SettingsNavItem>
        </SettingsNav>

        <SettingsPane
          description="Preferencias del espacio de trabajo guardadas en este navegador."
          title="General"
          value="general"
        >
          <SettingsGroup title="Apariencia">
            <SettingsRow
              description="El tema se aplica de inmediato y se guarda localmente."
              disabled={!isMounted}
              label="Tema"
            >
              <SettingsSegmented
                onValueChange={setTheme}
                options={THEME_OPTIONS}
                value={activeTheme}
              />
            </SettingsRow>
          </SettingsGroup>

          <SettingsGroup title="Evaluación en chat">
            <SettingsRow
              description="Se aplica a las conversaciones nuevas. Puedes cambiarlo desde el chat para esa conversación."
              label="Activar RAGAS por defecto"
              note="La evaluación se ejecuta después de la respuesta y realiza llamadas adicionales al modelo."
            >
              <SettingsSwitch
                checked={ragasDefault}
                onCheckedChange={setRagasDefault}
              />
            </SettingsRow>
          </SettingsGroup>
        </SettingsPane>

        <SettingsPane
          actions={
            <Button
              disabled={pipelineState.status === "loading"}
              onClick={reloadPipeline}
              size="sm"
              type="button"
              variant="outline"
            >
              <RefreshCwIcon aria-hidden="true" className="mr-1.5 size-3.5" />
              Actualizar
            </Button>
          }
          description="Configuración del servicio en ejecución. Solo lectura."
          title="Pipeline activo"
          value="pipeline"
        >
          <PipelinePaneContent onRetry={reloadPipeline} pipelineState={pipelineState} />
        </SettingsPane>

        <SettingsPane
          description="Compara ajustes de recuperación con el pipeline activo sobre el conjunto dorado de DIGEMID. Los cambios solo se usan en esta prueba."
          title="Modo de prueba"
          value="trial"
        >
          {pipelineState.status === "ready" ? (
            <PipelineTest
              active={pipelineState.pipeline.retrieval}
              embedded
              limits={pipelineState.pipeline.trial_limits}
            />
          ) : null}
        </SettingsPane>
      </SettingsPanel>
    </div>
  );
}
