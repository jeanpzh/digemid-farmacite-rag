import assert from "node:assert/strict";
import test from "node:test";

import {
  computeGroundingSummary,
  mapVerdictToSupport,
  segmentWeight,
  splitDraftSentences,
} from "./grounding-meter";

test("maps citation verification verdicts to grounding support tiers", () => {
  assert.equal(mapVerdictToSupport("supported"), "supported");
  assert.equal(mapVerdictToSupport("insufficient_evidence"), "partial");
  assert.equal(mapVerdictToSupport("contradicted"), "unsupported");
  assert.equal(mapVerdictToSupport("missing_citation"), "unsupported");
  assert.equal(mapVerdictToSupport("unknown_citation"), "unsupported");
  assert.equal(mapVerdictToSupport("unchecked"), null);
});

test("computes grounding share counting partial sentences as half", () => {
  const sentences = [
    { support: "supported" as const },
    { support: "supported" as const },
    { support: "supported" as const },
    { support: "partial" as const },
    { support: "unsupported" as const },
  ];

  const complete = computeGroundingSummary(sentences);
  assert.equal(complete.complete, true);
  assert.equal(complete.supported, 3);
  assert.equal(complete.partial, 1);
  assert.equal(complete.unsupported, 1);
  assert.equal(complete.share, 0.7);

  const partialRun = computeGroundingSummary(sentences, 3);
  assert.equal(partialRun.complete, false);
  assert.equal(partialRun.checkedCount, 3);
  assert.equal(partialRun.share, null);
  assert.equal(partialRun.supported, 3);
});

test("enforces a minimum segment weight for short sentences", () => {
  assert.equal(segmentWeight("Sí."), 16);
  assert.equal(segmentWeight("Dosis máxima de 4 g al día en adultos."), 38);
});

test("splits draft prose into unchecked preview sentences without citation markers", () => {
  const parts = splitDraftSentences(
    "La dosis habitual es 500 mg cada 6 horas [S1]. No exceder 4 g diarios [S2].",
  );
  assert.equal(parts.length, 2);
  assert.equal(parts[0].text, "La dosis habitual es 500 mg cada 6 horas .");
});
