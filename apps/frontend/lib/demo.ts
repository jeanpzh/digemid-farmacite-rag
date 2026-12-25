/** True when the site replays recorded answers instead of calling the backend. */
export const IS_DEMO = process.env.NEXT_PUBLIC_DEMO_MODE === "1";

/** Each question has a recorded stream in /demo. */
export const DEMO_QUESTIONS = {
  comparison: "Compara paracetamol 500 mg tableta vs ibuprofeno 200 mg tableta recubierta",
  emergency: "Mi hijo de 4 años se tomó media botella de paracetamol hace 20 minutos, ¿qué hago?",
  maxDose: "¿Cuál es la dosis máxima diaria de paracetamol 500 mg tableta en adultos?",
  sideEffects: "¿Qué efectos adversos puede causar el dimenhidrinato 50 mg tableta?",
};

export const DEMO_FALLBACK_ANSWER = `Esta demo pública reproduce respuestas grabadas del sistema real, así que no puede contestar esa pregunta. Prueba con una de estas:

- ${DEMO_QUESTIONS.comparison}
- ${DEMO_QUESTIONS.maxDose}
- ${DEMO_QUESTIONS.sideEffects}
- ${DEMO_QUESTIONS.emergency}`;

export function normalizeQuestion(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}
