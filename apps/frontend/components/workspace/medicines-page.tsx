"use client";

import {
  AlertTriangleIcon,
  CheckCircle2Icon,
  ChevronRightIcon,
  ClockIcon,
  FileTextIcon,
  Loader2Icon,
  PillIcon,
  RefreshCwIcon,
  ScaleIcon,
  SearchIcon,
  ShieldCheckIcon,
  SparklesIcon,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { ComparisonTableCard } from "@/components/workspace/comparison-table-card";
import { WorkspaceSection } from "@/components/workspace/workspace-section";
import { cn } from "@/lib/utils";
import {
  comparisonReadySchema,
  type Citation,
  type ComparisonReady,
} from "@/lib/validation/rag-stream";
import {
  FIELD_STATUS_LABELS,
  FIELD_TYPE_LABELS,
  POPULATION_LABELS,
  extractableDocumentsResponseSchema,
  medicineCardDetailSchema,
  medicineCardListResponseSchema,
  type ExtractableDocument,
  type MedicineCardDetail,
  type MedicineCardField,
  type MedicineCardSummary,
  type MedicineFieldStatus,
} from "@/lib/validation/medicine-cards";

type StatusFilter = "all" | "reviewed" | "draft" | "stale";
type ActiveTab = "cards" | "compare";

export function MedicinesPage() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("cards");
  const [cards, setCards] = useState<MedicineCardSummary[]>([]);
  const [documents, setDocuments] = useState<ExtractableDocument[]>([]);
  const [selectedCardId, setSelectedCardId] = useState<number | null>(null);
  const [selectedCard, setSelectedCard] = useState<MedicineCardDetail | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [extractingDocId, setExtractingDocId] = useState<number | null>(null);
  const [selectedDocToExtract, setSelectedDocToExtract] = useState<string>("");
  const [busyFieldId, setBusyFieldId] = useState<number | null>(null);
  const [approvingAll, setApprovingAll] = useState(false);
  const [compareLeftDocId, setCompareLeftDocId] = useState<string>("");
  const [compareRightDocId, setCompareRightDocId] = useState<string>("");
  const [comparePopulation, setComparePopulation] = useState<
    "general" | "adultos" | "pediatrico" | "embarazo"
  >("general");
  const [comparing, setComparing] = useState(false);
  const [comparisonData, setComparisonData] = useState<{
    comparison: ComparisonReady;
    citations: Citation[];
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadList = useCallback(async () => {
    try {
      const [cardsRes, docsRes] = await Promise.all([
        fetch("/api/v1/medicine-cards"),
        fetch("/api/v1/medicine-cards/documents"),
      ]);
      if (!cardsRes.ok) {
        throw new Error(`No se pudieron cargar las fichas (${cardsRes.status}).`);
      }
      const parsedCards = medicineCardListResponseSchema.parse(await cardsRes.json());
      setCards(parsedCards.cards);
      if (docsRes.ok) {
        const parsedDocs = extractableDocumentsResponseSchema.parse(await docsRes.json());
        setDocuments(parsedDocs.documents);
      }
      setError(null);
      return parsedCards.cards;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error cargando fichas de medicamentos.");
      return [];
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDetail = useCallback(async (cardId: number) => {
    setDetailLoading(true);
    try {
      const res = await fetch(`/api/v1/medicine-cards/${cardId}`);
      if (!res.ok) {
        throw new Error(`No se pudo cargar la ficha #${cardId}.`);
      }
      const parsed = medicineCardDetailSchema.parse(await res.json());
      setSelectedCard(parsed);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error cargando detalle de ficha.");
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetch("/api/v1/medicine-cards")
      .then((res) => {
        if (!res.ok) throw new Error(`No se pudieron cargar las fichas (${res.status}).`);
        return res.json();
      })
      .then((data) => {
        if (!active) return;
        const parsed = medicineCardListResponseSchema.parse(data);
        setCards(parsed.cards);
        if (parsed.cards.length > 0) {
          setSelectedCardId((prev) => prev ?? parsed.cards[0].id);
        }
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Error cargando fichas.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    fetch("/api/v1/medicine-cards/documents")
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!active || !data) return;
        const parsed = extractableDocumentsResponseSchema.parse(data);
        setDocuments(parsed.documents);
      })
      .catch(() => {});

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (selectedCardId == null) return;
    let active = true;
    fetch(`/api/v1/medicine-cards/${selectedCardId}`)
      .then((res) => {
        if (!res.ok) throw new Error(`No se pudo cargar la ficha #${selectedCardId}.`);
        return res.json();
      })
      .then((data) => {
        if (!active) return;
        setSelectedCard(medicineCardDetailSchema.parse(data));
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Error cargando detalle de ficha.");
        }
      })
      .finally(() => {
        if (active) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedCardId]);

  const filteredCards = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return cards.filter((card) => {
      if (statusFilter !== "all" && card.status !== statusFilter) return false;
      if (!q) return true;
      return (
        card.display_name.toLowerCase().includes(q) ||
        card.active_ingredient.toLowerCase().includes(q) ||
        card.filename.toLowerCase().includes(q)
      );
    });
  }, [cards, searchQuery, statusFilter]);

  const reviewedCount = useMemo(
    () => cards.filter((c) => c.status === "reviewed").length,
    [cards],
  );
  const draftCount = useMemo(
    () => cards.filter((c) => c.status === "draft").length,
    [cards],
  );
  const staleCount = useMemo(
    () => cards.filter((c) => c.status === "stale").length,
    [cards],
  );

  async function handleExtract() {
    const docId = Number(selectedDocToExtract);
    if (!docId) return;
    setExtractingDocId(docId);
    setError(null);
    try {
      const res = await fetch(`/api/v1/medicine-cards/extract/${docId}`, {
        method: "POST",
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || `No se pudo extraer la ficha (${res.status}).`);
      }
      const created = medicineCardDetailSchema.parse(await res.json());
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
      if (!res.ok) {
        throw new Error(`No se pudo actualizar el campo (${res.status}).`);
      }
      if (selectedCardId != null) {
        await Promise.all([loadDetail(selectedCardId), loadList()]);
      }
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
      if (!res.ok) {
        throw new Error(`No se pudieron aprobar los campos (${res.status}).`);
      }
      const updated = medicineCardDetailSchema.parse(await res.json());
      setSelectedCard(updated);
      await loadList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error aprobando la ficha.");
    } finally {
      setApprovingAll(false);
    }
  }

  async function handleCompare() {
    const leftId = Number(compareLeftDocId);
    const rightId = Number(compareRightDocId);
    if (!leftId || !rightId) return;
    setComparing(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/medicine-cards/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          left_document_id: leftId,
          right_document_id: rightId,
          population_focus: comparePopulation,
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || `No se pudo comparar (${res.status}).`);
      }
      const raw = await res.json();
      const parsedComparison = comparisonReadySchema.parse(raw.comparison);
      const parsedCitations: Citation[] = (raw.citations ?? []).map(
        (c: {
          id: string;
          label: string;
          excerpt: string;
          source: {
            document_id: string;
            document_version: string;
            chunk_id: string;
            filename: string;
            url: string | null;
          };
          location: {
            page: number;
            page_label: string | null;
            total_pages: number | null;
            start_index: number;
            end_index: number;
          };
        }) => ({
          id: c.id,
          label: c.label,
          excerpt: c.excerpt,
          source: {
            documentId: c.source.document_id,
            documentVersion: c.source.document_version,
            chunkId: c.source.chunk_id,
            filename: c.source.filename,
            url: c.source.url,
          },
          location: {
            page: c.location.page,
            pageLabel: c.location.page_label,
            totalPages: c.location.total_pages,
            startIndex: c.location.start_index,
            endIndex: c.location.end_index,
          },
        }),
      );
      setComparisonData({ comparison: parsedComparison, citations: parsedCitations });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error comparando presentaciones.");
    } finally {
      setComparing(false);
    }
  }

  return (
    <WorkspaceSection className="py-10 md:py-12">
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1.5">
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
            Conocimiento estructurado
          </p>
          <h1 className="font-editorial text-2xl font-semibold tracking-tight text-foreground md:text-3xl">
            Fichas y comparación de medicamentos
          </h1>
          <p className="max-w-3xl text-sm text-muted-foreground">
            Fichas verificadas por presentación DIGEMID y comparación lado a lado con citas independientes por página oficial.
          </p>
        </div>

        <div className="inline-flex rounded-xl border border-border bg-card p-1">
          <button
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors",
              activeTab === "cards"
                ? "bg-foreground text-background"
                : "text-muted-foreground hover:text-foreground",
            )}
            onClick={() => setActiveTab("cards")}
            type="button"
          >
            <PillIcon className="size-3.5" />
            Fichas ({cards.length})
          </button>
          <button
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors",
              activeTab === "compare"
                ? "bg-foreground text-background"
                : "text-muted-foreground hover:text-foreground",
            )}
            onClick={() => setActiveTab("compare")}
            type="button"
          >
            <ScaleIcon className="size-3.5" />
            Comparar lado a lado
          </button>
        </div>
      </header>
      {error ? (
        <div className="mb-4 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-700 dark:text-rose-300">
          {error}
        </div>
      ) : null}

      {activeTab === "compare" ? (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-3 rounded-2xl border border-border bg-card p-5 md:grid-cols-12">
            <div className="space-y-1.5 md:col-span-4">
              <label className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                Presentación A
              </label>
              <select
                aria-label="Presentación A"
                className="h-9 w-full rounded-lg border border-border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                onChange={(e) => setCompareLeftDocId(e.target.value)}
                value={compareLeftDocId}
              >
                <option value="">Selecciona medicamento A...</option>
                {documents
                  .filter((d) => !/^(?:ley-|ds-|rm-)/i.test(d.filename))
                  .map((doc) => (
                    <option key={doc.document_id} value={String(doc.document_id)}>
                      {doc.display_name || doc.filename}
                      {doc.card_status === "reviewed" ? " ✓" : ""}
                    </option>
                  ))}
              </select>
            </div>
            <div className="space-y-1.5 md:col-span-4">
              <label className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                Presentación B
              </label>
              <select
                aria-label="Presentación B"
                className="h-9 w-full rounded-lg border border-border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                onChange={(e) => setCompareRightDocId(e.target.value)}
                value={compareRightDocId}
              >
                <option value="">Selecciona medicamento B...</option>
                {documents
                  .filter((d) => !/^(?:ley-|ds-|rm-)/i.test(d.filename))
                  .map((doc) => (
                    <option key={doc.document_id} value={String(doc.document_id)}>
                      {doc.display_name || doc.filename}
                      {doc.card_status === "reviewed" ? " ✓" : ""}
                    </option>
                  ))}
              </select>
            </div>
            <div className="space-y-1.5 md:col-span-2">
              <label className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                Población
              </label>
              <select
                aria-label="Enfoque poblacional"
                className="h-9 w-full rounded-lg border border-border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                onChange={(e) =>
                  setComparePopulation(
                    e.target.value as "general" | "adultos" | "pediatrico" | "embarazo",
                  )
                }
                value={comparePopulation}
              >
                <option value="general">General</option>
                <option value="adultos">Adultos</option>
                <option value="pediatrico">Pediátrico</option>
                <option value="embarazo">Embarazo</option>
              </select>
            </div>
            <div className="flex items-end md:col-span-2">
              <Button
                className="w-full"
                disabled={
                  !compareLeftDocId ||
                  !compareRightDocId ||
                  compareLeftDocId === compareRightDocId ||
                  comparing
                }
                onClick={handleCompare}
                size="sm"
                type="button"
              >
                {comparing ? (
                  <>
                    <Loader2Icon className="mr-1.5 size-4 animate-spin" />
                    Comparando...
                  </>
                ) : (
                  <>
                    <ScaleIcon className="mr-1.5 size-4" />
                    Comparar
                  </>
                )}
              </Button>
            </div>
          </div>

          {comparisonData ? (
            <ComparisonTableCard
              citations={comparisonData.citations}
              comparison={comparisonData.comparison}
              onCitationClick={(cit) => {
                const targetUrl =
                  cit.source.url ||
                  `/api/v1/documents/${encodeURIComponent(cit.source.documentId)}/file#page=${cit.location.page}`;
                window.open(targetUrl, "_blank", "noopener,noreferrer");
              }}
            />
          ) : (
            <div className="rounded-2xl border border-dashed border-border bg-card/50 p-12 text-center text-sm text-muted-foreground">
              <ScaleIcon className="mx-auto mb-3 size-8 opacity-40" />
              Selecciona dos presentaciones DIGEMID (las marcadas con ✓ usan ficha verificada al instante) para comparar dosis máxima, contraindicaciones, embarazo e interacciones con citas independientes por celda.
            </div>
          )}
        </div>
      ) : (
        <>

      <div className="mb-6 grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="grid grid-cols-3 gap-3 lg:col-span-5">
          <StatCard label="Verificadas" tone="emerald" value={reviewedCount} />
          <StatCard label="En revisión" tone="amber" value={draftCount} />
          <StatCard label="Obsoletas" tone="rose" value={staleCount} />
        </div>
        <div className="flex flex-col justify-between gap-2 rounded-2xl border border-border bg-card p-4 lg:col-span-7">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">
              Extraer candidatos desde inserto publicado
            </span>
            <span className="text-xs text-muted-foreground">
              {documents.length} PDFs publicados
            </span>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <select
              aria-label="Seleccionar inserto DIGEMID publicado"
              className="h-9 flex-1 rounded-lg border border-border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              onChange={(e) => setSelectedDocToExtract(e.target.value)}
              value={selectedDocToExtract}
            >
              <option value="">Selecciona un documento publicado...</option>
              {documents.map((doc) => (
                <option key={doc.document_id} value={String(doc.document_id)}>
                  {doc.filename}
                  {doc.card_status ? ` · (${doc.card_status})` : " · (sin ficha)"}
                </option>
              ))}
            </select>
            <Button
              disabled={!selectedDocToExtract || extractingDocId !== null}
              onClick={handleExtract}
              size="sm"
              type="button"
            >
              {extractingDocId !== null ? (
                <>
                  <Loader2Icon className="mr-1.5 size-4 animate-spin" />
                  Extrayendo...
                </>
              ) : (
                <>
                  <SparklesIcon className="mr-1.5 size-4" />
                  Extraer ficha
                </>
              )}
            </Button>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-4">
          <div className="relative">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              aria-label="Buscar medicamento"
              className="h-9 w-full rounded-lg border border-border bg-card pr-3 pl-9 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Buscar principio activo o presentación..."
              type="search"
              value={searchQuery}
            />
          </div>

          <div className="flex flex-wrap gap-1.5">
            {(
              [
                ["all", "Todas"],
                ["reviewed", "Verificadas"],
                ["draft", "Borrador"],
                ["stale", "Obsoletas"],
              ] as const
            ).map(([key, label]) => (
              <button
                className={cn(
                  "rounded-lg px-2.5 py-1 text-xs font-medium transition-colors",
                  statusFilter === key
                    ? "bg-foreground text-background"
                    : "border border-border bg-card text-muted-foreground hover:text-foreground",
                )}
                key={key}
                onClick={() => setStatusFilter(key)}
                type="button"
              >
                {label}
              </button>
            ))}
          </div>

          <div className="space-y-2">
            {loading ? (
              <div className="flex items-center justify-center rounded-2xl border border-border bg-card p-8 text-sm text-muted-foreground">
                <Loader2Icon className="mr-2 size-4 animate-spin" />
                Cargando fichas...
              </div>
            ) : filteredCards.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-border bg-card/50 p-6 text-center text-sm text-muted-foreground">
                No hay fichas que coincidan con este filtro.
              </div>
            ) : (
              filteredCards.map((card) => {
                const active = card.id === selectedCardId;
                return (
                  <button
                    className={cn(
                      "w-full rounded-xl border p-3.5 text-left transition-colors",
                      active
                        ? "border-foreground/40 bg-card shadow-sm"
                        : "border-border bg-card/60 hover:bg-card",
                    )}
                    key={card.id}
                    onClick={() => {
                      setDetailLoading(true);
                      setSelectedCardId(card.id);
                    }}
                    type="button"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold text-foreground">
                          {card.display_name}
                        </p>
                        <p className="mt-0.5 truncate text-xs text-muted-foreground">
                          {card.active_ingredient}
                          {card.secondary_ingredients.length > 0
                            ? ` + ${card.secondary_ingredients.join(" + ")}`
                            : ""}
                          {card.strength ? ` · ${card.strength}` : ""}
                        </p>
                      </div>
                      <ChevronRightIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                    </div>
                    <div className="mt-2.5 flex flex-wrap items-center gap-2">
                      <CardStatusBadge status={card.status} />
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {card.counts.reviewed}/{card.counts.total} campos verificados
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        <div className="lg:col-span-8">
          {detailLoading ? (
            <div className="flex items-center justify-center rounded-2xl border border-border bg-card p-12 text-sm text-muted-foreground">
              <Loader2Icon className="mr-2 size-4 animate-spin" />
              Cargando detalle de la ficha...
            </div>
          ) : !selectedCard ? (
            <div className="rounded-2xl border border-dashed border-border bg-card/50 p-12 text-center text-sm text-muted-foreground">
              <PillIcon className="mx-auto mb-3 size-8 opacity-40" />
              Selecciona una ficha para revisar sus campos y citas por página, o extrae una nueva desde un PDF publicado.
            </div>
          ) : (
            <div className="space-y-4 rounded-2xl border border-border bg-card p-5">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-border pb-4">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-editorial text-xl font-semibold text-foreground">
                      {selectedCard.display_name}
                    </h2>
                    <CardStatusBadge status={selectedCard.status} />
                    {selectedCard.is_combination ? (
                      <span className="rounded-md border border-violet-500/35 bg-violet-500/10 px-2 py-0.5 text-[11px] font-medium text-violet-700 dark:text-violet-300">
                        Combinado
                      </span>
                    ) : null}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Principio activo: <strong className="text-foreground">{selectedCard.active_ingredient}</strong>
                    {selectedCard.secondary_ingredients.length > 0
                      ? ` + ${selectedCard.secondary_ingredients.join(" + ")}`
                      : ""}
                    {selectedCard.formulation ? ` · Forma: ${selectedCard.formulation}` : ""}
                    {selectedCard.strength ? ` · Concentración: ${selectedCard.strength}` : ""}
                  </p>
                  <p className="flex items-center gap-1.5 font-mono text-[11px] text-muted-foreground">
                    <FileTextIcon className="size-3.5" />
                    {selectedCard.filename} · hash {selectedCard.doc_hash.slice(0, 10)}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {selectedCard.fields.some((f) => f.status === "candidate") ? (
                    <Button
                      disabled={approvingAll}
                      onClick={handleApproveAll}
                      size="sm"
                      type="button"
                    >
                      {approvingAll ? (
                        <Loader2Icon className="mr-1.5 size-4 animate-spin" />
                      ) : (
                        <ShieldCheckIcon className="mr-1.5 size-4" />
                      )}
                      Aprobar pendientes
                    </Button>
                  ) : null}
                  <Button
                    disabled={extractingDocId !== null}
                    onClick={() => {
                      setSelectedDocToExtract(String(selectedCard.document_id));
                      setExtractingDocId(selectedCard.document_id);
                      fetch(`/api/v1/medicine-cards/extract/${selectedCard.document_id}`, {
                        method: "POST",
                      })
                        .then((r) => {
                          if (!r.ok) throw new Error(`Error al re-extraer (${r.status}).`);
                          return r.json();
                        })
                        .then((data) => {
                          setSelectedCard(medicineCardDetailSchema.parse(data));
                          return loadList();
                        })
                        .catch((err) => {
                          setError(err instanceof Error ? err.message : "Error al re-extraer.");
                        })
                        .finally(() => setExtractingDocId(null));
                    }}
                    size="sm"
                    type="button"
                    variant="outline"
                  >
                    <RefreshCwIcon className="mr-1.5 size-3.5" />
                    Re-extraer
                  </Button>
                </div>
              </div>

              <div className="space-y-3">
                {selectedCard.fields.map((field) => (
                  <div
                    className="rounded-xl border border-border bg-background/60 p-4"
                    key={field.id}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-semibold uppercase tracking-[0.12em] text-foreground">
                          {FIELD_TYPE_LABELS[field.field_type]}
                        </span>
                        <span className="rounded-md border border-border bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
                          {POPULATION_LABELS[field.population] ?? field.population}
                        </span>
                        <FieldStatusBadge status={field.status} />
                        <span className="rounded-md border border-border bg-card px-2 py-0.5 font-mono text-[11px] text-muted-foreground">
                          Pág. {field.source_page}
                        </span>
                      </div>

                      <div className="flex items-center gap-1.5">
                        {field.status !== "reviewed" && field.status !== "missing" ? (
                          <Button
                            disabled={busyFieldId === field.id}
                            onClick={() => handleFieldStatus(field, "reviewed")}
                            size="xs"
                            type="button"
                          >
                            <CheckCircle2Icon className="mr-1 size-3.5" />
                            Aprobar
                          </Button>
                        ) : null}
                        {field.status !== "conflicting" ? (
                          <Button
                            disabled={busyFieldId === field.id}
                            onClick={() => handleFieldStatus(field, "conflicting")}
                            size="xs"
                            type="button"
                            variant="outline"
                          >
                            <AlertTriangleIcon className="mr-1 size-3.5" />
                            Conflicto
                          </Button>
                        ) : null}
                      </div>
                    </div>

                    <p className="mt-2.5 text-sm font-medium text-foreground">
                      {field.value_text || (
                        <span className="italic text-muted-foreground">
                          Sin evidencia explícita en este inserto.
                        </span>
                      )}
                      {field.unit &&
                      field.value_text &&
                      !field.value_text.toLowerCase().includes(field.unit.toLowerCase()) ? (
                        <span className="ml-1.5 font-mono text-xs text-muted-foreground">
                          ({field.unit})
                        </span>
                      ) : null}
                    </p>

                    {field.qualifier ? (
                      <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
                        <strong className="text-foreground/80">Calificador clínico:</strong>{" "}
                        {field.qualifier}
                      </p>
                    ) : null}

                    <blockquote className="mt-3 rounded-lg border-l-2 border-border bg-muted/40 px-3 py-2 text-xs leading-relaxed text-muted-foreground">
                      “{field.source_excerpt}”
                    </blockquote>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
        </>
      )}
    </WorkspaceSection>
  );
}

function StatCard({
  label,
  tone,
  value,
}: {
  label: string;
  tone: "emerald" | "amber" | "rose";
  value: number;
}) {
  const toneClass =
    tone === "emerald"
      ? "text-emerald-700 dark:text-emerald-300"
      : tone === "amber"
        ? "text-amber-700 dark:text-amber-300"
        : "text-rose-700 dark:text-rose-300";
  return (
    <div className="rounded-2xl border border-border bg-card p-4">
      <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">
        {label}
      </p>
      <p className={cn("mt-1 font-mono text-2xl font-semibold", toneClass)}>{value}</p>
    </div>
  );
}

function CardStatusBadge({ status }: { status: MedicineCardSummary["status"] }) {
  if (status === "reviewed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
        <ShieldCheckIcon className="size-3" />
        Verificada
      </span>
    );
  }
  if (status === "stale") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-rose-500/35 bg-rose-500/10 px-2 py-0.5 text-[11px] font-medium text-rose-700 dark:text-rose-300">
        <AlertTriangleIcon className="size-3" />
        Obsoleta
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-700 dark:text-amber-300">
      <ClockIcon className="size-3" />
      Borrador
    </span>
  );
}

function FieldStatusBadge({ status }: { status: MedicineFieldStatus }) {
  const cls =
    status === "reviewed"
      ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
      : status === "candidate"
        ? "border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300"
        : status === "conflicting" || status === "stale"
          ? "border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300"
          : "border-border bg-muted text-muted-foreground";
  return (
    <span className={cn("rounded-md border px-2 py-0.5 text-[11px] font-medium", cls)}>
      {FIELD_STATUS_LABELS[status]}
    </span>
  );
}
