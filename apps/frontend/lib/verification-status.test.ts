import assert from "node:assert/strict";
import test from "node:test";

import {
  annotateFlaggedMarkers,
  findUncoveredText,
  getAnswerTrustStatus,
} from "./verification-status";

const answer =
  "  Dosis 500 mg [S1].\n\nNo combinar [S2]. Evitar alcohol [S2].";
const trimmed = answer.trim();
const labels = new Set(["S1", "S2"]);
const span = (from: string, through: string) => {
  const start = trimmed.indexOf(from);
  return { start, end: trimmed.indexOf(through, start) + through.length };
};
const claim = (
  from: string,
  through: string,
  verdict: "supported" | "insufficient_evidence",
) => ({
  claim: from,
  ...span(from, through),
  cited_labels: [through.slice(1, -1)],
  resolved_chunk_ids: [],
  verdict,
  reason: "",
});

test("tags only the marker inside the flagged claim span", () => {
  const claims = [
    claim("Dosis", "[S1]", "supported"),
    claim("No combinar", "[S2]", "supported"),
    claim("Evitar alcohol", "[S2]", "insufficient_evidence"),
  ];
  assert.equal(
    annotateFlaggedMarkers(answer, claims, labels),
    "  Dosis 500 mg [S1].\n\nNo combinar [S2]. Evitar alcohol [S2!2].",
  );
});

test("skips tagging when the span does not contain the marker", () => {
  const bad = { ...claim("Evitar alcohol", "[S2]", "insufficient_evidence"), start: 0, end: 5 };
  assert.equal(annotateFlaggedMarkers(answer, [bad], labels), answer);
});

test("leaves markers for labels outside the streamed citations untouched", () => {
  const unknown = claim("Evitar alcohol", "[S2]", "insufficient_evidence");
  assert.equal(annotateFlaggedMarkers(answer, [unknown], new Set(["S1"])), answer);
});

test("only a clean, finished report counts as verified", () => {
  assert.equal(getAnswerTrustStatus(0, undefined).kind, "no-sources");
  assert.equal(getAnswerTrustStatus(2, undefined).kind, "checking");
  assert.equal(getAnswerTrustStatus(2, { status: "loading" }).kind, "checking");
  assert.equal(
    getAnswerTrustStatus(2, { status: "error", message: "x" }).kind,
    "unavailable",
  );
  const report = {
    claims: [claim("Dosis", "[S1]", "supported")],
    supported_count: 1,
    flagged_count: 0,
    missing_citation_count: 0,
    unknown_citation_count: 0,
    unchecked_count: 0,
    judge_model: "",
    latency_ms: 0,
  };
  assert.equal(getAnswerTrustStatus(2, { status: "ready", data: report }).kind, "verified");
  assert.equal(
    getAnswerTrustStatus(2, { status: "ready", data: { ...report, flagged_count: 1 } }).kind,
    "flagged",
  );
  assert.equal(
    getAnswerTrustStatus(2, { status: "ready", data: { ...report, unchecked_count: 1 } }).kind,
    "partial",
  );
});

const spansOf = (text: string, ...parts: string[]) => {
  const chars = Array.from(text.trim()).join("");
  return parts.map((part) => {
    const start = Array.from(chars.slice(0, chars.indexOf(part))).length;
    return { start, end: start + Array.from(part).length };
  });
};

test("finds nothing uncovered when claims span the whole answer", () => {
  const text = " 💊 Dosis máxima de 4 g [S1].\n- No combinar con alcohol [S2]. ";
  const claims = spansOf(text, "💊 Dosis máxima de 4 g [S1].", "No combinar con alcohol [S2].");
  assert.deepEqual(findUncoveredText(text, claims), { segments: [], citedCount: 0 });
});

test("reports text the verifier skipped so it is never hidden from the reader", () => {
  const text = "No usar en caso de:\n- Asma [S1]\n- Menores de 12 años [S1].\n\nSuspenda el uso y consulte a su médico.";
  const uncovered = findUncoveredText(text, spansOf(text, "Menores de 12 años [S1]."));
  assert.deepEqual(uncovered.segments, [
    "No usar en caso de:",
    "Asma [S1]",
    "Suspenda el uso y consulte a su médico.",
  ]);
  assert.equal(uncovered.citedCount, 1);
});

test("counts list numbers as content because the sentence view cannot show them", () => {
  const text = "1. Lave la zona afectada.\n2. Aplique la crema.";
  const uncovered = findUncoveredText(text, spansOf(text, "Lave la zona afectada.", "Aplique la crema."));
  assert.deepEqual(uncovered.segments, ["1.", "2."]);
});

test("a cited line outside the report prevents a verified status", () => {
  const data = {
    claims: [claim("Dosis", "[S1]", "supported")],
    supported_count: 1,
    flagged_count: 0,
    missing_citation_count: 0,
    unknown_citation_count: 0,
    unchecked_count: 0,
    judge_model: "",
    latency_ms: 0,
  };
  assert.deepEqual(getAnswerTrustStatus(1, { status: "ready", data }, 2), { kind: "partial", unchecked: 2, total: 1 });
});
