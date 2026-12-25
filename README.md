# DIGEMID Farmacite RAG

Production cited RAG assistant for Peruvian OTC pharmaceutical documentation (DIGEMID). Combines a clinical safety triage gate, provenance-aware semantic caching, hybrid Spanish full-text + `pgvector` retrieval with AWS Bedrock reranking, post-stream claim-to-page citation verification, per-turn cost/latency telemetry, and a human-in-the-loop RAGAS feedback workflow.

> For document consultation only — not a substitute for medical, pharmaceutical, or regulatory advice. For active medical emergencies in Peru, call **SAMU 106**, **Bomberos 116**, or **Línea 113 Salud (MINSA)**.

---

## Architecture & Request Flow

```mermaid
flowchart TD
    U[User Question] --> T["1. Safety Triage (#10)<br/>Deterministic <1ms + Nova Micro"]
    T -->|Urgent overdose / emergency| E["Immediate Reviewed Response<br/>SAMU 106 · Bomberos 116 · MINSA 113<br/>(0.1 ms · $0.00 · skips RAG)"]
    T -->|Caution: pregnancy / pediatric| B["Attach Clinical Caution Banner<br/>(bypasses cache)"]
    T -->|Normal standalone| C["2. Provenance Cache (#11)<br/>Exact key -> Guarded pgvector"]
    C -->|Hit + live revision & published docs| H["Instant Cited Replay<br/>(~495 ms exact / ~757 ms paraphrase · $0.00)"]
    C -->|Miss| R["3. Hybrid Retrieval + Rerank (#2)<br/>Nova Micro Router -> pgvector HNSW + Spanish FTS<br/>-> RRF Fusion -> amazon.rerank-v1:0 (RRF fallback)"]
    B --> R
    R --> G["4. Grounded Streaming + Telemetry (#12)<br/>Nova Lite streams [S#] citations + data-metrics<br/>+ conditional cache write"]
    G --> V["5. Async Claim Verification (#1)<br/>Nova 2 Lite audits each claim vs its exact [S#] page<br/>(+0 ms TTFT)"]
    G --> F["6. Feedback -> Golden Queue (#3)<br/>Auto-PII redaction -> /evals adjudication & replay"]
```

---

## Workspace Features

| Route | Capabilities |
| --- | --- |
| `/chat` | Cited streaming Q&A, **Quechua Sureño (Cusco-Collao) & plain-language mode** (cross-lingual clinical Spanish rewrite + plain-Spanish toggle + verified Spanish clinical reference), **medicine box photo identification** (EXIF-stripped Bedrock Nova Lite vision -> editable confirmation -> cited leaflet Q&A), inline PDF page preview, side-by-side cited medicine comparison tables (`data-comparison`), urgent/caution safety banners, collapsible per-turn latency/token/USD cost bar (`Ficha verificada` / `Comparación verificada` / `Quechua Sureño` / `Lenguaje sencillo` / `Caché exacta` / `Caché semántica` badges), async per-claim citation verification with clickable source links, opt-in live RAGAS toggle, and thumbs-down problem reporting. |
| `/medicines` | Structured per-medicine cards keyed by presentation (active ingredient, formulation, strength, population, units, clinical qualifiers, verbatim excerpt & exact PDF page) with 1-click Bedrock candidate extraction, human review/approval workflow, automatic stale invalidation on source replacement, and a side-by-side **Comparar lado a lado** picker. |
| `/evals` | RAGAS run history & deltas (`Faithfulness`, `Context Precision`, `Context Recall`, `Response Relevancy`, `Refusal`, `p95` retrieval) plus the **Cola de feedback** reviewer tab (PII redaction, duplicate merging, 1-click live RAGAS replay, isolated `regression_feedback` JSON export). |
| `/sources` | Published DIGEMID document library with layout-aware PDF table parsing (`pdfplumber`), upload, staging, version replacement, and transactional cache invalidation on publish. |
| `/settings` | Light/dark theme, active models, PDF parser (`pdfplumber-layout-tables-v1`), retrieval mode (`vector` / `hybrid` / `hybrid_rerank`), and an A/B **Modo de prueba** runner against the DIGEMID golden set. |

---

Spanish voice dictation and playback can be enabled in the [backend voice settings](apps/backend/README.md#spanish-voice).

## Measured Benchmarks (Live Supabase + AWS Bedrock)

### 1. Retrieval Ablation (`uv run benchmark-retrieval`, `n=18`, 47 published DIGEMID PDFs)

| Mode | DocR@5 | PageR@5 | Overall MRR | Exact-Strength MRR (`n=7`) | Brand/Salt MRR (`n=4`) | Refusal | p95 Total | Rerank $/1k | Fallback |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `vector` (`Titan V2` + HNSW) | 100.0% | 94.1% | 0.620 | 0.493 | 0.646 | 100.0% | 2,184 ms | — | — |
| `hybrid` (`pgvector` + Spanish FTS + RRF) | 100.0% | 94.1% | 0.732 | 0.636 | 0.750 | 100.0% | 1,911 ms | — | — |
| `hybrid_rerank` (`cohere.rerank-v3-5:0`, `us-east-1`) | 100.0% | 100.0% | 0.858 | 1.000 | 0.583 | 100.0% | 1,884 ms | $2.00 | 0.0% |
| `hybrid_rerank` (`amazon.rerank-v1:0`, `us-west-2`, default) | 100.0% | **100.0%** | **0.941** | **1.000** | **0.875** | **100.0%** | 2,527 ms | **$1.00** | **0.0%** |

### 2. End-to-End RAGAS Golden Suite (`uv run eval-rag`, fixed `Nova Lite` generator + `Nova 2 Lite` judge)

| Run | Mode | Faithfulness | Context Precision | Context Recall | Response Relevancy | Refusal | Avg Retrieval | p95 Retrieval |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `#2` | `vector` | 100.0% | 82.6% | 90.7% | 64.3% | 100.0% | 1,073 ms | 2,073 ms |
| `#3` | `hybrid` (RRF) | 100.0% | 69.9% | 96.3% | 68.0% | 100.0% | 1,242 ms | 2,197 ms |
| `#4` | `hybrid_rerank` | **100.0%** | **88.4%** | **100.0%** | **69.1%** | **100.0%** | 1,393 ms | 2,281 ms |

### 3. Safety, Verification, Cache & Table Parsing Benchmarks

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

---

## Quick Links

| Path | Description |
| --- | --- |
| [apps/frontend](apps/frontend/README.md) | Next.js 16 workspace, citation PDF viewer, `/evals`, `/sources`, `/settings` |
| [apps/backend](apps/backend/README.md) | FastAPI API, retrieval/safety/cache/verification services & ingestion scripts |
| [apps/backend/migrations](apps/backend/migrations) | Additive SQL migrations (`001`–`011`: `pgvector` HNSW, Spanish FTS + `pg_trgm`, RAGAS, feedback queue, provenance cache, structured medicine cards) |
| [apps/backend/evals](apps/backend/evals) | Golden QA, retrieval, citation-verification, safety-triage, semantic-cache, table-parsing, and medicine-cards benchmark datasets |
| [.env.example](.env.example) | Root environment template |

---

## Quickstart

1. **Configure env**
   ```bash
   cp .env.example .env
   ```
   Set `SUPABASE_DB_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and AWS credentials (`AWS_PROFILE` locally or an IAM role in production) for Bedrock (`CHAT_PROVIDER=bedrock`, `EMBEDDING_PROVIDER=bedrock`, `RETRIEVAL_MODE=hybrid_rerank`).

   For the frontend, create `apps/frontend/.env.local`:
   ```env
   BACKEND_API_URL=http://127.0.0.1:8000
   ```

2. **Run backend**
   ```bash
   cd apps/backend
   uv sync --frozen
   uv run uvicorn app.main:app --reload
   ```

3. **Run frontend**
   ```bash
   cd apps/frontend
   pnpm install --frozen-lockfile
   pnpm dev
   ```
   Open <http://localhost:3000>.

4. **MCP Server for external agents (Claude Desktop / Cursor / T3 Code)**
   ```bash
   cd apps/backend
   uv run digemid-mcp --transport stdio
   ```
   Exposes three read-only tools (`search_digemid`, `get_medicine_card`, `list_published_sources`) with bounded payloads (`<= 16 KB`), per-client sliding-window quotas, redacted query logs, untrusted-evidence handling notices, and strict `publication='published'` enforcement.

5. **Docker (optional)**
   ```bash
   docker compose up --build app
   ```
   The default API image excludes PDF parsing, scraping, and Ollama. Run `docker compose --profile indexing run --build --rm indexer` for ingestion.

   To include the Ollama client and start a local server with persistent model storage, run
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.ollama.yml up --build
   ```
   Set `CHAT_PROVIDER=ollama` and `MODEL_NAME` to use a model you have pulled on that server. The override keeps the existing provider defaults.

   Compose passes through `AWS_PROFILE` when set. For a local profile, mount its configuration and credentials read-only at `/home/appuser/.aws` in the container.

---

## Verify & Benchmark

```bash
# Unit tests (132 passing) + frontend checks
cd apps/backend && uv run pytest -q
cd ../frontend && pnpm lint && pnpm build

# Evaluation & benchmark CLIs (from apps/backend)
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
