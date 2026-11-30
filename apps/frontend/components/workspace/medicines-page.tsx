"use client";

import { Combobox } from "@base-ui/react/combobox";
import { AlertTriangleIcon, CheckCircle2Icon, ChevronDownIcon, ChevronRightIcon, ClockIcon, Loader2Icon, PillIcon, RefreshCwIcon, ScaleIcon, SearchIcon, ShieldCheckIcon, SparklesIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/chatcn/dialog";
import { ResizableGroup, ResizableHandle, ResizablePanel } from "@/components/ui/chatcn/resizable";
import { SourceDocument } from "@/components/ui/chatcn/source-document";
import { StatCard, StatCardGroup } from "@/components/ui/chatcn/stat-card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ComparisonTableCard } from "@/components/workspace/comparison-table-card";
import { MedicineEvidence, type MedicineEvidenceSource } from "@/components/workspace/medicine-evidence";
import { MobileSidebarTrigger } from "@/components/workspace/mobile-sidebar-trigger";
import { WorkspaceSection } from "@/components/workspace/workspace-section";
import { useChatcnShellMedia } from "@/hooks/use-chatcn-shell-media";
import { cn } from "@/lib/utils";
import { FIELD_STATUS_LABELS, FIELD_TYPE_LABELS, POPULATION_LABELS, extractableDocumentsResponseSchema, medicineCardDetailSchema, medicineCardListResponseSchema, type ExtractableDocument, type MedicineCardDetail, type MedicineCardField, type MedicineCardSummary, type MedicineFieldStatus } from "@/lib/validation/medicine-cards";
import { comparisonReadySchema, type Citation, type ComparisonReady } from "@/lib/validation/rag-stream";

type StatusFilter = "all" | "reviewed" | "draft" | "stale";
type PopulationFocus = "general" | "adultos" | "pediatrico" | "embarazo";
type ComparisonPayload = { comparison: ComparisonReady; citations: Citation[] };

const SELECT_CLS = "h-9 w-full rounded-lg border border-border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring";
const CARD_BADGE: Record<MedicineCardSummary["status"], { cls: string; label: string; icon: React.ReactNode }> = {
  reviewed: { cls: "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300", label: "Verificada", icon: <ShieldCheckIcon className="size-3" /> },
  stale: { cls: "border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300", label: "Obsoleta", icon: <AlertTriangleIcon className="size-3" /> },
  draft: { cls: "border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300", label: "En revisión", icon: <ClockIcon className="size-3" /> },
};

function DocumentPicker({
  disabled,
  documents,
  id,
  label,
  onChange,
  value,
}: {
  disabled?: boolean;
  documents: ExtractableDocument[];
  id: string;
  label: string;
  onChange: (value: string) => void;
  value: string;
}) {
  const selected = documents.find((doc) => String(doc.document_id) === value) ?? null;
  return (
    <Combobox.Root
      disabled={disabled}
      isItemEqualToValue={(item, current) => item.document_id === current.document_id}
      items={documents}
      itemToStringLabel={(doc) => doc.display_name ? `${doc.display_name} · ${doc.filename}` : doc.filename}
      onValueChange={(doc) => onChange(doc ? String(doc.document_id) : "")}
      value={selected}
    >
      <Combobox.InputGroup className="relative min-w-0 flex-1">
        <Combobox.Input
          aria-label={label}
          className="h-9 w-full rounded-lg border border-border bg-background ps-3 pe-8 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          id={id}
          placeholder="Buscar inserto…"
        />
        <Combobox.Trigger aria-label={label} className="absolute inset-y-0 end-0 grid w-8 place-items-center text-muted-foreground">
          <ChevronDownIcon aria-hidden="true" className="size-4" />
        </Combobox.Trigger>
      </Combobox.InputGroup>
      <Combobox.Portal>
        <Combobox.Positioner className="z-50 w-(--anchor-width)" sideOffset={4}>
          <Combobox.Popup className="max-h-[min(16rem,var(--available-height))] overflow-y-auto rounded-lg border border-border bg-popover p-1 text-sm text-popover-foreground shadow-lg">
            <Combobox.Empty className="px-2 py-2 text-muted-foreground">No se encontraron insertos.</Combobox.Empty>
            <Combobox.List>
              {(doc: ExtractableDocument) => (
                <Combobox.Item className="cursor-default rounded-md px-2 py-1.5 data-highlighted:bg-muted" key={doc.document_id} value={doc}>
                  {doc.display_name ? `${doc.display_name} · ${doc.filename}` : doc.filename}
                  {doc.card_status ? <span className="ms-2 text-xs text-muted-foreground">{CARD_BADGE[doc.card_status].label}</span> : null}
                </Combobox.Item>
              )}
            </Combobox.List>
          </Combobox.Popup>
        </Combobox.Positioner>
      </Combobox.Portal>
    </Combobox.Root>
  );
}

function MedicineCompareTab({
  activeCitationId,
  compareLeftDocId,
  comparePopulation,
  compareRightDocId,
  comparing,
  comparisonData,
  medicineDocs,
  onCompare,
  onCitationClick,
  onLeftChange,
  onPopulationChange,
  onRightChange,
}: {
  activeCitationId: string | null;
  compareLeftDocId: string;
  comparePopulation: PopulationFocus;
  compareRightDocId: string;
  comparing: boolean;
  comparisonData: ComparisonPayload | null;
  medicineDocs: ExtractableDocument[];
  onCompare: () => void;
  onCitationClick: (citation: Citation) => void;
  onLeftChange: (val: string) => void;
  onPopulationChange: (val: PopulationFocus) => void;
  onRightChange: (val: string) => void;
}) {
  const selectors = [
    { id: "compare-left-doc", label: "Presentación A", value: compareLeftDocId, onChange: onLeftChange },
    { id: "compare-right-doc", label: "Presentación B", value: compareRightDocId, onChange: onRightChange },
  ] as const;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-3 rounded-2xl border border-border bg-card p-5 md:grid-cols-12">
        {selectors.map(({ id, label, value, onChange }) => (
          <div className="space-y-1.5 md:col-span-4" key={id}>
            <label className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted-foreground" htmlFor={id}>{label}</label>
            <DocumentPicker disabled={comparing} documents={medicineDocs} id={id} label={label} onChange={onChange} value={value} />
          </div>
        ))}
        <div className="space-y-1.5 md:col-span-2">
          <label className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted-foreground" htmlFor="compare-population">Población</label>
          <select aria-label="Enfoque poblacional" className={SELECT_CLS} disabled={comparing} id="compare-population" onChange={(e) => onPopulationChange(e.target.value as PopulationFocus)} value={comparePopulation}>
            <option value="general">General</option><option value="adultos">Adultos</option><option value="pediatrico">Pediátrico</option><option value="embarazo">Embarazo</option>
          </select>
        </div>
        <div className="flex items-end md:col-span-2">
          <Button className="w-full" disabled={!compareLeftDocId || !compareRightDocId || compareLeftDocId === compareRightDocId || comparing} onClick={onCompare} size="sm" type="button">
            {comparing ? <><Loader2Icon className="mr-1.5 size-4 animate-spin" />Comparando...</> : <><ScaleIcon className="mr-1.5 size-4" />Comparar</>}
          </Button>
        </div>
      </div>
      {comparisonData ? (
        <ComparisonTableCard
          active={activeCitationId !== null}
          activeCitationId={activeCitationId}
          citations={comparisonData.citations}
          comparison={comparisonData.comparison}
          onCitationClick={onCitationClick}
        />
      ) : comparing ? (
        <p className="text-sm text-muted-foreground" role="status">Buscando evidencia para ambas presentaciones…</p>
      ) : (
        <div className="rounded-2xl border border-dashed border-border bg-card/50 p-12 text-center text-sm text-muted-foreground">
          <ScaleIcon className="mx-auto mb-3 size-8 opacity-40" />
          Selecciona dos presentaciones DIGEMID para comparar sus campos clínicos y consultar la fuente de cada dato.
        </div>
      )}
    </div>
  );
}

function MedicineCardsList({
  filteredCards,
  loading,
  onSearchChange,
  onSelectCard,
  onStatusFilterChange,
  searchQuery,
  selectedCardId,
  statusFilter,
}: {
  filteredCards: MedicineCardSummary[];
  loading: boolean;
  onSearchChange: (val: string) => void;
  onSelectCard: (id: number) => void;
  onStatusFilterChange: (status: StatusFilter) => void;
  searchQuery: string;
  selectedCardId: number | null;
  statusFilter: StatusFilter;
}) {
  return (
    <div className="flex h-full min-w-0 flex-col gap-3 rounded-xl border border-border bg-card p-3">
      <h2 className="text-sm font-semibold">Medicamentos <span className="font-normal text-muted-foreground">· {filteredCards.length}</span></h2>
      <div className="relative">
        <SearchIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
        <input aria-label="Buscar medicamento" className="h-9 w-full rounded-lg border border-border bg-card pr-3 pl-9 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring" onChange={(e) => onSearchChange(e.target.value)} placeholder="Buscar principio activo o presentación..." type="search" value={searchQuery} />
      </div>
      <div className="flex flex-wrap gap-1.5">
        {([["all", "Todas"], ["reviewed", "Verificadas"], ["draft", "En revisión"], ["stale", "Obsoletas"]] as const).map(([key, label]) => (
          <button aria-pressed={statusFilter === key} className={cn("rounded-lg px-2.5 py-1 text-xs font-medium transition-colors", statusFilter === key ? "bg-foreground text-background" : "border border-border bg-card text-muted-foreground hover:text-foreground")} key={key} onClick={() => onStatusFilterChange(key)} type="button">{label}</button>
        ))}
      </div>
      <div className="max-h-72 min-h-0 space-y-1 overflow-y-auto lg:max-h-none">
        {loading ? (
          <div className="flex items-center justify-center rounded-2xl border border-border bg-card p-8 text-sm text-muted-foreground"><Loader2Icon className="mr-2 size-4 animate-spin" />Cargando fichas...</div>
        ) : filteredCards.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-border bg-card/50 p-6 text-center text-sm text-muted-foreground">No hay fichas que coincidan con este filtro.</div>
        ) : filteredCards.map((card) => (
          <button aria-current={card.id === selectedCardId || undefined} className={cn("w-full rounded-lg border p-2.5 text-left transition-colors", card.id === selectedCardId ? "border-chatcn-accent/40 bg-chatcn-accent/5" : "border-transparent hover:bg-muted")} key={card.id} onClick={() => onSelectCard(card.id)} type="button">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-foreground">{card.display_name}</p>
                <p className="mt-0.5 truncate text-xs text-muted-foreground">{card.active_ingredient}{card.secondary_ingredients.length ? ` + ${card.secondary_ingredients.join(" + ")}` : ""}{card.strength ? ` · ${card.strength}` : ""}</p>
              </div>
              <ChevronRightIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
            </div>
            <div className="mt-2.5 flex flex-wrap items-center gap-2">
              <CardStatusBadge status={card.status} />
              <span className="font-mono text-[11px] text-muted-foreground">{card.counts.reviewed}/{card.counts.total} campos verificados</span>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}

function MedicineCardDetailPanel({
  approvingAll,
  activeEvidenceId,
  busyFieldId,
  detailLoading,
  extractingDocId,
  onApproveAll,
  onEvidence,
  onFieldStatus,
  onReextract,
  selectedCard,
}: {
  approvingAll: boolean;
  activeEvidenceId: string | null;
  busyFieldId: number | null;
  detailLoading: boolean;
  extractingDocId: number | null;
  onApproveAll: () => void;
  onEvidence: (evidence: MedicineEvidenceSource) => void;
  onFieldStatus: (field: MedicineCardField, status: MedicineFieldStatus) => void;
  onReextract: (docId: number) => void;
  selectedCard: MedicineCardDetail | null;
}) {
  if (detailLoading) {
    return <div className="flex items-center justify-center rounded-2xl border border-border bg-card p-12 text-sm text-muted-foreground"><Loader2Icon className="mr-2 size-4 animate-spin" />Cargando detalle de la ficha...</div>;
  }
  if (!selectedCard) {
    return <div className="rounded-2xl border border-dashed border-border bg-card/50 p-12 text-center text-sm text-muted-foreground"><PillIcon className="mx-auto mb-3 size-8 opacity-40" />Selecciona una ficha para revisar sus campos y citas por página, o extrae una nueva desde un PDF publicado.</div>;
  }

  return (
    <div className="rounded-xl border border-border bg-card p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-border pb-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-editorial text-xl font-semibold text-foreground">{selectedCard.display_name}</h2>
            <CardStatusBadge status={selectedCard.status} />
            {selectedCard.is_combination ? <span className="rounded-md border border-violet-500/35 bg-violet-500/10 px-2 py-0.5 text-[11px] font-medium text-violet-700 dark:text-violet-300">Combinado</span> : null}
          </div>
          <p className="text-sm text-muted-foreground">{[selectedCard.strength, selectedCard.formulation].filter(Boolean).join(" · ")}</p>
          {selectedCard.is_combination ? (
            <p className="text-xs text-muted-foreground">{[selectedCard.active_ingredient, ...selectedCard.secondary_ingredients].join(" + ")}</p>
          ) : null}
          <p className="text-xs text-muted-foreground">{selectedCard.counts.reviewed}/{selectedCard.counts.total} campos verificados</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {selectedCard.fields.some((f) => f.status === "candidate") ? (
            <Button disabled={approvingAll} onClick={onApproveAll} size="sm" type="button">
              {approvingAll ? <Loader2Icon className="mr-1.5 size-4 animate-spin" /> : <ShieldCheckIcon className="mr-1.5 size-4" />}Aprobar pendientes
            </Button>
          ) : null}
          <Button disabled={extractingDocId !== null} onClick={() => onReextract(selectedCard.document_id)} size="sm" type="button" variant="outline">
            <RefreshCwIcon className="mr-1.5 size-3.5" />Re-extraer
          </Button>
        </div>
      </div>
      <div className="divide-y divide-border">
        {selectedCard.fields.map((field) => (
          <div className="py-4 last:pb-0" key={field.id}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold">{FIELD_TYPE_LABELS[field.field_type]}</h3>
                <span className="rounded-md border border-border bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">{POPULATION_LABELS[field.population] ?? field.population}</span>
                <FieldStatusBadge status={field.status} />
              </div>
              <div className="flex items-center gap-1.5">
                {field.status !== "reviewed" && field.status !== "missing" ? <Button disabled={busyFieldId === field.id} onClick={() => onFieldStatus(field, "reviewed")} size="xs" type="button"><CheckCircle2Icon className="mr-1 size-3.5" />Aprobar</Button> : null}
                {field.status !== "conflicting" ? <Button disabled={busyFieldId === field.id} onClick={() => onFieldStatus(field, "conflicting")} size="xs" type="button" variant="outline"><AlertTriangleIcon className="mr-1 size-3.5" />Conflicto</Button> : null}
              </div>
            </div>
            <p className="mt-2.5 text-sm font-medium text-foreground">
              {field.value_text || <span className="italic text-muted-foreground">Sin evidencia explícita en este inserto.</span>}
              {field.unit && field.value_text && !field.value_text.toLowerCase().includes(field.unit.toLowerCase()) ? <span className="ml-1.5 font-mono text-xs text-muted-foreground">({field.unit})</span> : null}
            </p>
            {field.qualifier ? <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">{field.qualifier}</p> : null}
            {field.source_excerpt.trim() && field.source_page > 0 ? (
              <SourceDocument
                active={activeEvidenceId === `field-${field.id}`}
                aria-label={`Ver evidencia de ${FIELD_TYPE_LABELS[field.field_type]}, ${field.source_filename}, página ${field.source_page}`}
                className="ms-0 mt-3 max-w-full"
                document={{ title: field.source_filename }}
                onOpen={() => onEvidence({
                  id: `field-${field.id}`,
                  excerpt: field.source_excerpt,
                  location: { page: field.source_page },
                  source: {
                    documentId: String(field.source_document_id),
                    documentVersion: field.source_doc_hash,
                    filename: field.source_filename,
                    url: field.source_document_id === selectedCard.document_id && field.source_doc_hash === selectedCard.doc_hash ? selectedCard.source_url : null,
                  },
                })}
                page={field.source_page}
                viewer="none"
              />
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
}

export function MedicinesPage() {
  const [activeTab, setActiveTab] = useState<"cards" | "compare">("cards");
  const [cards, setCards] = useState<MedicineCardSummary[]>([]);
  const [documents, setDocuments] = useState<ExtractableDocument[]>([]);
  const [selectedCardId, setSelectedCardId] = useState<number | null>(null);
  const [selectedCard, setSelectedCard] = useState<MedicineCardDetail | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadingDetailFor, setLoadingDetailFor] = useState<AbortSignal | null>(null);
  const [detailRevision, setDetailRevision] = useState(0);
  const [extractingDocId, setExtractingDocId] = useState<number | null>(null);
  const [selectedDocToExtract, setSelectedDocToExtract] = useState("");
  const [busyFieldId, setBusyFieldId] = useState<number | null>(null);
  const [approvingAll, setApprovingAll] = useState(false);
  const [compareLeftDocId, setCompareLeftDocId] = useState("");
  const [compareRightDocId, setCompareRightDocId] = useState("");
  const [comparePopulation, setComparePopulation] = useState<PopulationFocus>("general");
  const [comparing, setComparing] = useState(false);
  const [comparisonData, setComparisonData] = useState<ComparisonPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [evidence, setEvidence] = useState<MedicineEvidenceSource | null>(null);
  const evidenceTrigger = useRef<HTMLElement | null>(null);
  const detailsRegion = useRef<HTMLDivElement>(null);
  const wideCatalog = useChatcnShellMedia("(min-width: 64rem)");
  const dockEvidence = useChatcnShellMedia("(min-width: 80rem)");

  const loadList = useCallback(async () => {
    try {
      const [cardsRes, docsRes] = await Promise.all([fetch("/api/v1/medicine-cards"), fetch("/api/v1/medicine-cards/documents")]);
      if (!cardsRes.ok) throw new Error(`No se pudieron cargar las fichas (${cardsRes.status}).`);
      const parsedCards = medicineCardListResponseSchema.parse(await cardsRes.json());
      setCards(parsedCards.cards);
      if (parsedCards.cards.length > 0) setSelectedCardId((prev) => prev ?? parsedCards.cards[0].id);
      if (docsRes.ok) setDocuments(extractableDocumentsResponseSchema.parse(await docsRes.json()).documents);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error cargando fichas de medicamentos.");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDetail = useCallback(async (cardId: number, signal: AbortSignal) => {
    setLoadingDetailFor(signal);
    try {
      const res = await fetch(`/api/v1/medicine-cards/${cardId}`, { signal });
      if (!res.ok) throw new Error(`No se pudo cargar la ficha #${cardId}.`);
      const card = medicineCardDetailSchema.parse(await res.json());
      if (!signal.aborted) {
        setSelectedCard(card);
        setError(null);
      }
    } catch (err) {
      if (!signal.aborted) setError(err instanceof Error ? err.message : "Error cargando detalle de ficha.");
    } finally {
      setLoadingDetailFor((current) => current === signal ? null : current);
    }
  }, []);

  useEffect(() => {
    const id = window.setTimeout(() => { void loadList(); }, 0);
    return () => window.clearTimeout(id);
  }, [loadList]);
  useEffect(() => {
    if (selectedCardId == null) return;
    const controller = new AbortController();
    const id = window.setTimeout(() => { void loadDetail(selectedCardId, controller.signal); }, 0);
    return () => {
      window.clearTimeout(id);
      controller.abort();
    };
  }, [selectedCardId, detailRevision, loadDetail]);

  const medicineDocs = useMemo(() => documents.filter((d) => !/^(?:ley-|ds-|rm-)/i.test(d.filename)), [documents]);
  const filteredCards = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return cards.filter((c) => (statusFilter === "all" || c.status === statusFilter) && (!q || c.display_name.toLowerCase().includes(q) || c.active_ingredient.toLowerCase().includes(q) || c.filename.toLowerCase().includes(q)));
  }, [cards, searchQuery, statusFilter]);

  async function runExtract(docId: number) {
    if (!docId) return;
    setExtractingDocId(docId);
    setError(null);
    try {
      const res = await fetch(`/api/v1/medicine-cards/extract/${docId}`, { method: "POST" });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || `No se pudo extraer la ficha (${res.status}).`);
      }
      const created = medicineCardDetailSchema.parse(await res.json());
      setEvidence(null);
      setSelectedCardId(created.id);
      setSelectedCard(created);
      await loadList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error extrayendo la ficha.");
    } finally {
      setExtractingDocId(null);
    }
  }

  async function handleFieldStatus(field: MedicineCardField, status: MedicineFieldStatus) {
    setBusyFieldId(field.id);
    setError(null);
    try {
      const res = await fetch(`/api/v1/medicine-cards/fields/${field.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, reviewed_by: "revisor-ui" }),
      });
      if (!res.ok) throw new Error(`No se pudo actualizar el campo (${res.status}).`);
      setDetailRevision((revision) => revision + 1);
      await loadList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error actualizando campo.");
    } finally {
      setBusyFieldId(null);
    }
  }

  async function handleApproveAll() {
    if (!selectedCard) return;
    setApprovingAll(true);
    setError(null);
    try {
      const res = await fetch(`/api/v1/medicine-cards/${selectedCard.id}/approve-all`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reviewed_by: "revisor-ui" }),
      });
      if (!res.ok) throw new Error(`No se pudieron aprobar los campos (${res.status}).`);
      const updated = medicineCardDetailSchema.parse(await res.json());
      setSelectedCard((card) => card?.id === updated.id ? updated : card);
      await loadList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error aprobando la ficha.");
    } finally {
      setApprovingAll(false);
    }
  }

  async function handleCompare() {
    const leftId = Number(compareLeftDocId), rightId = Number(compareRightDocId);
    if (!leftId || !rightId || leftId === rightId) return;
    setComparing(true);
    setComparisonData(null);
    setEvidence(null);
    setError(null);
    try {
      const res = await fetch("/api/v1/medicine-cards/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ left_document_id: leftId, right_document_id: rightId, population_focus: comparePopulation }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || `No se pudo comparar (${res.status}).`);
      }
      const raw = await res.json();
      const parsedCitations: Citation[] = (raw.citations ?? []).map((c: { id: string; label: string; excerpt: string; source: { document_id: string; document_version: string; chunk_id: string; filename: string; url: string | null }; location: { page: number; page_label: string | null; total_pages: number | null; start_index: number; end_index: number } }) => ({
        id: c.id, label: c.label, excerpt: c.excerpt,
        source: { documentId: c.source.document_id, documentVersion: c.source.document_version, chunkId: c.source.chunk_id, filename: c.source.filename, url: c.source.url },
        location: { page: c.location.page, pageLabel: c.location.page_label, totalPages: c.location.total_pages, startIndex: c.location.start_index, endIndex: c.location.end_index },
      }));
      setComparisonData({ comparison: comparisonReadySchema.parse(raw.comparison), citations: parsedCitations });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error comparando presentaciones.");
    } finally {
      setComparing(false);
    }
  }

  function showEvidence(source: MedicineEvidenceSource) {
    evidenceTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setEvidence(source);
  }

  function closeEvidence() {
    setEvidence(null);
    if (dockEvidence) evidenceTrigger.current?.focus();
  }

  const catalog = (
    <MedicineCardsList
      filteredCards={filteredCards}
      loading={loading}
      onSearchChange={setSearchQuery}
      onSelectCard={(id) => {
        setSelectedCardId(id);
        setEvidence(null);
        if (!wideCatalog) detailsRegion.current?.scrollIntoView({ block: "start" });
      }}
      onStatusFilterChange={setStatusFilter}
      searchQuery={searchQuery}
      selectedCardId={selectedCardId}
      statusFilter={statusFilter}
    />
  );
  const detail = (
    <MedicineCardDetailPanel
      activeEvidenceId={evidence?.id ?? null}
      approvingAll={approvingAll}
      busyFieldId={busyFieldId}
      detailLoading={loadingDetailFor !== null}
      extractingDocId={extractingDocId}
      onApproveAll={() => void handleApproveAll()}
      onEvidence={showEvidence}
      onFieldStatus={(field, status) => void handleFieldStatus(field, status)}
      onReextract={(docId) => { setSelectedDocToExtract(String(docId)); void runExtract(docId); }}
      selectedCard={selectedCard?.id === selectedCardId ? selectedCard : null}
    />
  );
  const evidencePanel = evidence && <MedicineEvidence evidence={evidence} onClose={closeEvidence} />;

  return (
    <WorkspaceSection className="max-w-7xl py-8 md:py-10">
      <Tabs
        className="gap-5"
        onValueChange={(value) => {
          if (value !== "cards" && value !== "compare") return;
          setActiveTab(value);
          setEvidence(null);
        }}
        value={activeTab}
      >
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <MobileSidebarTrigger />
            <h1 className="font-editorial text-2xl font-semibold tracking-tight md:text-3xl">Fichas de medicamentos</h1>
          </div>
          <TabsList aria-label="Medicamentos" className="max-w-full">
            <TabsTrigger className="px-2.5" value="cards"><PillIcon aria-hidden="true" className="size-3.5" />Fichas</TabsTrigger>
            <TabsTrigger className="px-2.5" value="compare"><ScaleIcon aria-hidden="true" className="size-3.5" />Comparar medicamentos</TabsTrigger>
          </TabsList>
        </header>

        {error ? <p className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-700 dark:text-rose-300" role="alert">{error}</p> : null}

        <TabsContent value="cards">
          <div className="mb-5 grid gap-4 lg:grid-cols-2">
            <StatCardGroup
              aria-label="Resumen de fichas de medicamentos"
              className="[&>[data-slot=stat-card]]:flex-[1_1_7rem]"
            >
              <StatCard label="Verificadas" loading={loading} locale="es-PE" value={cards.filter((c) => c.status === "reviewed").length} />
              <StatCard label="En revisión" loading={loading} locale="es-PE" value={cards.filter((c) => c.status === "draft").length} />
              <StatCard label="Obsoletas" loading={loading} locale="es-PE" value={cards.filter((c) => c.status === "stale").length} />
            </StatCardGroup>
            <div className="flex flex-col justify-center gap-2 rounded-xl border border-border bg-card p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="text-sm font-medium" htmlFor="extract-document">Inserto para extracción</label>
                <span className="text-xs text-muted-foreground">{documents.length} PDF publicados</span>
              </div>
              <div className="flex flex-col gap-2 sm:flex-row">
                <DocumentPicker disabled={extractingDocId !== null} documents={documents} id="extract-document" label="Inserto para extracción" onChange={setSelectedDocToExtract} value={selectedDocToExtract} />
                <Button className="h-9" disabled={!selectedDocToExtract || extractingDocId !== null} onClick={() => void runExtract(Number(selectedDocToExtract))} size="sm" type="button">
                  {extractingDocId !== null ? <><Loader2Icon className="size-4 animate-spin" />Extrayendo…</> : <><SparklesIcon className="size-4" />Extraer ficha</>}
                </Button>
              </div>
            </div>
          </div>

          {wideCatalog ? (
            <ResizableGroup autoSaveId="medicine-cards" className="h-[max(34rem,calc(100dvh-18rem))]">
              <ResizablePanel defaultSize={30} id="medicine-catalog" minSize="230px">{catalog}</ResizablePanel>
              <ResizableHandle aria-label="Cambiar ancho del catálogo" className="mx-1" withGrip />
              <ResizablePanel className="chatcn-scroll overflow-y-auto" defaultSize={70} id="medicine-detail" minSize="300px">{detail}</ResizablePanel>
              {dockEvidence && evidencePanel ? (
                <>
                  <ResizableHandle aria-label="Cambiar ancho de la evidencia" className="mx-1" withGrip />
                  <ResizablePanel className="rounded-xl border border-border" defaultSize={36} id="medicine-evidence" minSize="310px">
                    {evidencePanel}
                  </ResizablePanel>
                </>
              ) : null}
            </ResizableGroup>
          ) : (
            <div className="space-y-4">
              {catalog}
              <div className="scroll-mt-4" ref={detailsRegion}>{detail}</div>
            </div>
          )}
        </TabsContent>

        <TabsContent className={cn("min-w-0", dockEvidence && evidence && "grid grid-cols-[minmax(0,1fr)_minmax(19rem,34%)] items-start gap-4")} value="compare">
          <MedicineCompareTab
            activeCitationId={evidence?.id ?? null}
            compareLeftDocId={compareLeftDocId}
            comparePopulation={comparePopulation}
            compareRightDocId={compareRightDocId}
            comparing={comparing}
            comparisonData={comparisonData}
            medicineDocs={medicineDocs}
            onCitationClick={showEvidence}
            onCompare={() => void handleCompare()}
            onLeftChange={(value) => { setCompareLeftDocId(value); setComparisonData(null); setEvidence(null); }}
            onPopulationChange={(value) => { setComparePopulation(value); setComparisonData(null); setEvidence(null); }}
            onRightChange={(value) => { setCompareRightDocId(value); setComparisonData(null); setEvidence(null); }}
          />
          {dockEvidence && evidencePanel ? (
            <aside aria-label="Evidencia documental" className="h-[min(44rem,75dvh)] overflow-hidden rounded-xl border border-border">
              {evidencePanel}
            </aside>
          ) : null}
        </TabsContent>
      </Tabs>

      <Dialog open={Boolean(evidence) && !dockEvidence} onOpenChange={(open) => { if (!open) closeEvidence(); }}>
        <DialogContent
          className="h-[min(44rem,calc(100dvh-2rem))]"
          finalFocus={evidenceTrigger}
          showClose={false}
          size="lg"
        >
          {evidence ? (
            <MedicineEvidence
              evidence={evidence}
              onClose={closeEvidence}
              renderTitle={(title) => <DialogTitle className="pe-0">{title}</DialogTitle>}
            />
          ) : null}
        </DialogContent>
      </Dialog>
    </WorkspaceSection>
  );
}

function CardStatusBadge({ status }: { status: MedicineCardSummary["status"] }) {
  const b = CARD_BADGE[status];
  return <span className={cn("inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium", b.cls)}>{b.icon}{b.label}</span>;
}

function FieldStatusBadge({ status }: { status: MedicineFieldStatus }) {
  const cls = status === "reviewed" ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300" : status === "candidate" ? "border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300" : status === "conflicting" || status === "stale" ? "border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300" : "border-border bg-muted text-muted-foreground";
  return <span className={cn("rounded-md border px-2 py-0.5 text-[11px] font-medium", cls)}>{FIELD_STATUS_LABELS[status]}</span>;
}
