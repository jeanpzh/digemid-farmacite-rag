import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { DEMO_QUESTIONS, normalizeQuestion } from "./demo";

const recording = (name: string) =>
  JSON.parse(readFileSync(new URL(`../demo/${name}.json`, import.meta.url), "utf8")) as {
    question: string;
    events: { type: string }[];
  };

test("every suggested demo question has a complete recorded answer", () => {
  const files = {
    comparison: "comparacion",
    emergency: "emergencia-sobredosis",
    maxDose: "paracetamol-dosis-maxima",
    sideEffects: "dimenhidrinato-efectos",
  };
  for (const [key, file] of Object.entries(files)) {
    const { question, events } = recording(file);
    assert.equal(question, DEMO_QUESTIONS[key as keyof typeof DEMO_QUESTIONS]);
    assert.ok(events.some((event) => event.type === "text-delta"));
    assert.ok(!events.some((event) => event.type === "error"));
  }
});

test("matches a recorded question regardless of accents, case and punctuation", () => {
  assert.equal(
    normalizeQuestion("cual es la dosis maxima diaria de PARACETAMOL 500 mg tableta en adultos"),
    normalizeQuestion(DEMO_QUESTIONS.maxDose),
  );
});
