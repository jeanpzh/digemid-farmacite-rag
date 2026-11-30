"use client";

import { FileTextIcon, PillIcon, ShieldCheckIcon, TagsIcon } from "lucide-react";
import type { ReactNode } from "react";

import { EmptyState, type EmptyStateSuggestion } from "@/components/ui/chatcn/empty-state";

const STARTER_SUGGESTIONS: EmptyStateSuggestion[] = [
  {
    icon: <FileTextIcon aria-hidden="true" />,
    label: "Ibuprofeno sin receta",
    prompt: "¿El ibuprofeno 200 mg está incluido como medicamento de venta sin receta?",
  },
  {
    icon: <ShieldCheckIcon aria-hidden="true" />,
    label: "Dosis de diclofenaco en gel",
    prompt: "¿Cuál es la posología y la dosis máxima diaria del diclofenaco sódico en gel?",
  },
  {
    icon: <TagsIcon aria-hidden="true" />,
    label: "Presentaciones de paracetamol",
    prompt: "¿Qué presentaciones de paracetamol figuran en el listado de venta sin receta?",
  },
  {
    icon: <PillIcon aria-hidden="true" />,
    label: "Advertencias de paracetamol 500 mg",
    prompt: "¿Qué advertencias contiene la ficha técnica de paracetamol 500 mg?",
  },
];

export function ChatWelcome({
  composer,
  onSelectSuggestion,
}: {
  composer: ReactNode;
  onSelectSuggestion: (prompt: string) => void;
}) {
  return (
    <EmptyState
      className="min-h-full"
      composer={composer}
      description="Consulte fichas técnicas, indicaciones y advertencias respaldadas por documentación oficial de DIGEMID."
      onSuggestion={onSelectSuggestion}
      suggestions={STARTER_SUGGESTIONS}
      title="¿Qué medicamento o norma necesita revisar?"
    />
  );
}
