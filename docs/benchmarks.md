# Benchmarks

Measured against live Supabase and AWS Bedrock. The datasets are small and hand-built, so read them as regression checks, not as proof of clinical accuracy.

## 1. Retrieval Ablation (`uv run benchmark-retrieval`, `n=18`, 47 published DIGEMID PDFs)

| Mode | DocR@5 | PageR@5 | Overall MRR | Exact-Strength MRR (`n=7`) | Brand/Salt MRR (`n=4`) | Refusal | p95 Total | Rerank $/1k | Fallback |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `vector` (`Titan V2` + HNSW) | 100.0% | 94.1% | 0.620 | 0.493 | 0.646 | 100.0% | 2,184 ms | — | — |
| `hybrid` (`pgvector` + Spanish FTS + RRF) | 100.0% | 94.1% | 0.732 | 0.636 | 0.750 | 100.0% | 1,911 ms | — | — |
| `hybrid_rerank` (`cohere.rerank-v3-5:0`, `us-east-1`) | 100.0% | 100.0% | 0.858 | 1.000 | 0.583 | 100.0% | 1,884 ms | $2.00 | 0.0% |
| `hybrid_rerank` (`amazon.rerank-v1:0`, `us-west-2`, default) | 100.0% | **100.0%** | **0.941** | **1.000** | **0.875** | **100.0%** | 2,527 ms | **$1.00** | **0.0%** |

## 2. End-to-End RAGAS Golden Suite (`uv run eval-rag`, fixed `Nova Lite` generator + `Nova 2 Lite` judge)

| Run | Mode | Faithfulness | Context Precision | Context Recall | Response Relevancy | Refusal | Avg Retrieval | p95 Retrieval |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `#2` | `vector` | 100.0% | 82.6% | 90.7% | 64.3% | 100.0% | 1,073 ms | 2,073 ms |
| `#3` | `hybrid` (RRF) | 100.0% | 69.9% | 96.3% | 68.0% | 100.0% | 1,242 ms | 2,197 ms |
| `#4` | `hybrid_rerank` | **100.0%** | **88.4%** | **100.0%** | **69.1%** | **100.0%** | 1,393 ms | 2,281 ms |

## 3. Safety, Verification, Cache & Table Parsing Benchmarks

| Subsystem | CLI Command | Key Measured Results |
| --- | --- | --- |
| **Claim-level Citation Verification** | `uv run benchmark-citations` (`n=12` / 13 claims) | **100%** unsupported-claim recall, **100%** precision, **100%** wrong-page catch rate, `840 ms` p50 async (**+0 ms** TTFT) |
| **Clinical Safety Triage** | `uv run benchmark-safety` (`n=18` synthetic) | **18/18 (100%)** policy accuracy, **5/5 (100%)** urgent recall, **0/13 (0%)** false escalations, `p50 = 0.0 ms`, `p95 = 484 ms` |
| **Provenance Semantic Cache** | `uv run benchmark-cache` | **2/2** exact & **4/4** paraphrase hits, **0/5 (0%)** unsafe false hits on clinical hard negatives, **100%** sensitive bypass, transactional invalidation verified (`4,204 ms` miss -> `495 ms` exact / `757 ms` semantic hit, `$0.00`) |
| **Layout-Aware PDF Table Parsing** | `uv run benchmark-tables` (`4` PDFs, `58` pages, `13` tables, `10` table + `1` prose cases) | Header-to-cell accuracy **`60.0% -> 100.0%`**, structured-row preservation **`0.0% -> 100.0%`**, prose regression **`100.0%`**, `3.67 -> 3.72` chunks/page, `0` failures, **`$0.00`/page** (`p50 = 1,112 ms/PDF` ingest-only) |
| **Structured Per-Medicine Cards** | `uv run benchmark-cards` (`8` reviewed presentations, `11` held-out cases) | Exact-fact accuracy **`87.5% -> 100.0%`**, unsupported facts **`12.5 -> 0.0 / 100`**, `p50` latency **`2,688 ms -> 389 ms` (-85.5%)**, total cost **`$0.0114 -> $0.00004` (-99.7%)**, **`2/2`** ambiguous presentations clarified, **`1/1`** pediatric missing-field fallback, **`0%`** stale exposure on replacement |
| **Medicine Comparison Mode** | `uv run benchmark-comparison` (`n=8`: cards, card+retrieval, look-alikes, missing product, positional follow-up) | Entity evidence coverage **`25.0% -> 100.0%`**, source attribution accuracy **`12.5% -> 100.0%`**, **`0`** cross-product misattributions (`90/90` cited cells), missing-product abstention **`0% -> 100%`**, `p50` first row **`3,569 ms -> 1,571 ms`** (`631 ms` warm card pairs), **`-85.2%`** cost |
| **Ask With a Medicine Box Photo** | `uv run benchmark-photo` (`8` boxes: clean, glare, partial label, near-identical strength, out-of-corpus) | **`100.0%`** field exact match, **`100.0%`** top-1 product match, **`100.0%`** partial-label confirmation, **`0.0%`** out-of-corpus false acceptance, **`100.0%`** end-to-end cited PDF page (`p50 = 1,200 ms` identify / `384 ms` confirm->answer, **`$0.000186`/photo**, EXIF stripped & zero retention) |
| **Quechua Sureño & Plain-Language Mode** | `uv run benchmark-quechua` (`8` paired Spanish ↔ Quechua Cusco-Collao cases) | Cross-lingual `PageR@5` **`75.0% -> 87.5%` (+12.5 pp, parity with Spanish baseline `87.5%`)**, rewrite `p95 = 937 ms`; **Plain Spanish**: `100%` numeric & qualifier preservation (`87.5%` cited page); **Quechua Sureño**: `87.5%` numeric, `100%` qualifier, `87.5%` cited page, `100%` Spanish DIGEMID reference |
| **DIGEMID MCP Server (`stdio`)** | `uv run benchmark-mcp` (`n=6` agent eval + contract & parity checks) | **`100%`** retrieval parity, **`0`** staged/archived docs leaked (`47` published), agent exact facts **`50.0% -> 100.0%`**, evidence coverage **`0.0% -> 100.0%`**, correct-page citations **`0.0% -> 83.3%`**, `100%` call success (`p50 = 1,656 ms`, `p95 = 2,121 ms`, `p95 = 4.9 KB`) |
| **Feedback-to-Golden Replay** | `uv run eval-rag --feedback-only` | Auto-PII redaction (DNI, phone, email, name), idempotent/deduped intake, isolated `regression_feedback` split |

## Reproduce

From `apps/backend`, with the full stack configured. These commands call live services and cost money.

```bash
uv run eval-rag --retrieval-mode hybrid_rerank
uv run benchmark-retrieval
uv run benchmark-citations
uv run benchmark-safety
uv run benchmark-cache
uv run benchmark-tables
uv run benchmark-cards
uv run benchmark-comparison
uv run benchmark-photo
uv run benchmark-quechua
uv run benchmark-mcp
uv run benchmark-voice --vocabulary digemid-es-us
```
