"use client";

import { FileTextIcon, PillIcon, ScaleIcon, ShieldCheckIcon, SirenIcon, TagsIcon } from "lucide-react";
import type { ReactNode } from "react";

import { EmptyState, type EmptyStateSuggestion } from "@/components/ui/chatcn/empty-state";
import { DEMO_QUESTIONS, IS_DEMO } from "@/lib/demo";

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

const DEMO_SUGGESTIONS: EmptyStateSuggestion[] = [
  { icon: <PillIcon aria-hidden="true" />, label: "Efectos adversos del dimenhidrinato", prompt: DEMO_QUESTIONS.sideEffects },
  { icon: <ScaleIcon aria-hidden="true" />, label: "Comparar paracetamol e ibuprofeno", prompt: DEMO_QUESTIONS.comparison },
  { icon: <ShieldCheckIcon aria-hidden="true" />, label: "Dosis máxima de paracetamol", prompt: DEMO_QUESTIONS.maxDose },
  { icon: <SirenIcon aria-hidden="true" />, label: "Posible sobredosis", prompt: DEMO_QUESTIONS.emergency },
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
      description={
        IS_DEMO
          ? "Demo con respuestas grabadas del sistema real. Elija una pregunta y abra sus citas para ver la página exacta del inserto."
          : "Consulte fichas técnicas, indicaciones y advertencias respaldadas por documentación oficial de DIGEMID."
      }
      onSuggestion={onSelectSuggestion}
      suggestions={IS_DEMO ? DEMO_SUGGESTIONS : STARTER_SUGGESTIONS}
      title="¿Qué medicamento o norma necesita revisar?"
    />
  );
}
