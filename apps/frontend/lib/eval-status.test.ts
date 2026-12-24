import assert from "node:assert/strict";
import test from "node:test";

import { caseStatus, criticalFactAccuracy } from "./eval-status";

// Run #4, ibuprofeno 200 mg: wrong interval, 88% RAGAS average.
const wrongInterval = {
  category: "standalone" as const,
  faithfulness: 1,
  context_precision: 0.7944,
  context_recall: 1,
  response_relevancy: 0.7136,
};

test("a missing critical fact fails a case that passes on its RAGAS average", () => {
  assert.equal(caseStatus(wrongInterval), "passed");
  assert.equal(caseStatus(wrongInterval, { passed: false, missing: ["Intervalo: 4 horas"] }), "failed");
});

test("critical facts do not rescue a low RAGAS average", () => {
  assert.equal(caseStatus({ ...wrongInterval, faithfulness: 0.2 }, { passed: true, missing: [] }), "failed");
});

test("out-of-domain cases depend only on the refusal", () => {
  assert.equal(caseStatus({ category: "out_of_domain", passed_refusal: true }), "passed");
  assert.equal(caseStatus({ category: "out_of_domain", passed_refusal: false }), "failed");
});

test("accuracy is null for runs without critical facts", () => {
  assert.equal(criticalFactAccuracy({}), null);
  assert.equal(
    criticalFactAccuracy({ metadata: { critical_facts: { a: { passed: true, missing: [] }, b: { passed: false, missing: ["x"] } } } }),
    0.5,
  );
});
