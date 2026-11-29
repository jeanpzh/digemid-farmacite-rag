import assert from "node:assert/strict";
import test from "node:test";

import {
  annotateFlaggedMarkers,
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
