import assert from "node:assert/strict";
import test from "node:test";

import {
  formatCostUsd,
  formatDurationMs,
  summarizeTurnMetrics,
} from "./turn-metrics";

test("formats milliseconds and seconds cleanly", () => {
  assert.equal(formatDurationMs(null), "—");
  assert.equal(formatDurationMs(412.6), "413 ms");
  assert.equal(formatDurationMs(1250), "1.25 s");
});

test("formats sub-cent USD costs without hiding unknown values", () => {
  assert.equal(formatCostUsd(null), "—");
  assert.equal(formatCostUsd(0), "$0.00");
  assert.equal(formatCostUsd(0.000004), "<$0.00001");
  assert.equal(formatCostUsd(0.000042), "$0.00004");
  assert.equal(formatCostUsd(0.0152), "$0.0152");
});

test("summarizes turn metrics stages and returns null tokens when any stage is unknown", () => {
  const full = summarizeTurnMetrics({
    durations_ms: {
      router: 420,
      pgvector: 180,
      lexical: 95,
      fusion: 1.2,
      rerank: 210,
      retrieval: 900,
      generation: 500,
    },
    marks_ms: { first_token: 910 },
    usage: [
      { stage: "router", provider: "bedrock", model: "nova-micro", input_tokens: 100, output_tokens: 20 },
      { stage: "rerank", provider: "bedrock", model: "cohere.rerank-v3-5:0", input_tokens: 0, output_tokens: 0, requests: 1 },
      { stage: "answer", provider: "bedrock", model: "nova-lite", input_tokens: 500, output_tokens: 80 },
    ],
    estimated_cost_usd: 0.002055,
    pricing_date: "2026-11-28",
  });

  assert.equal(full.firstTokenMs, 910);
  assert.equal(full.totalMs, 1400);
  assert.equal(full.totalTokens, 700);
  assert.deepEqual(
    full.stageRows.map((row) => row.key),
    ["router", "pgvector", "lexical", "fusion", "rerank", "retrieval", "generation"],
  );

  const partial = summarizeTurnMetrics({
    durations_ms: { retrieval: 700 },
    marks_ms: {},
    usage: [
      { stage: "router", provider: "bedrock", model: "nova-micro", input_tokens: 100, output_tokens: 20 },
      { stage: "answer", provider: "bedrock", model: "nova-lite", input_tokens: null, output_tokens: null },
    ],
    estimated_cost_usd: null,
    pricing_date: null,
  });

  assert.equal(partial.totalTokens, null);
});
