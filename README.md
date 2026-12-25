# Farmacite: cited answers about Peruvian medicines

[![CI](https://github.com/jeanpzh/digemid-farmacite-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/jeanpzh/digemid-farmacite-rag/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/demo-rag.jeanpzh.dev-2563eb)](https://rag.jeanpzh.dev)
![Next.js 16](https://img.shields.io/badge/Next.js-16-black)
![FastAPI](https://img.shields.io/badge/FastAPI-Python_3.14-009688)
![AWS Bedrock](https://img.shields.io/badge/AWS-Bedrock-ff9900)
![pgvector](https://img.shields.io/badge/Postgres-pgvector-336791)

Ask about an over-the-counter medicine sold in Peru and get an answer in Spanish where each claim links to the exact page of the official leaflet published by DIGEMID, the national drug regulator. A second model then checks every claim against the page it cites.

![A cited answer is checked claim by claim, a citation opens the exact PDF page, and a possible overdose shows emergency numbers](docs/images/demo.gif)

**[Try the live demo](https://rag.jeanpzh.dev)**. It replays answers recorded from the real system, so it needs no account and no API keys.

> For consulting documents only. It does not replace medical advice. In an emergency in Peru, call **SAMU 106**, **Bomberos 116** or **Línea 113 Salud (MINSA)**.

## The problem

Medicine leaflets are long PDFs, and the same drug comes in several strengths and forms. A plain RAG chatbot will happily give the dose of a 500 mg tablet to someone asking about drops for a child. Here a fluent wrong answer is worse than no answer, so the system is built to cite, check itself and decline.

| Verified, cited answer | Two medicines side by side | Possible overdose |
| --- | --- | --- |
| ![Answer with numbered citations and a support meter](docs/images/verified-answer.png) | ![Comparison table next to the cited PDF page](docs/images/comparison.png) | ![Emergency numbers shown instead of an answer](docs/images/emergency.png) |

## Engineering decisions

- **Safety runs before retrieval.** Rules catch a likely overdose in under 1 ms, skip the LLM and show emergency numbers. Unclear cases go to a small classifier, and if it is down the system assumes the worst. [`safety_triage.py`](apps/backend/app/services/safety_triage.py)
- **Every claim is audited after streaming.** The answer appears at once, then a judge model compares each claim with its cited page and flags the ones it does not support. [`citation_verifier.py`](apps/backend/app/services/citation_verifier.py)
- **Reviewed facts skip the LLM.** Common facts come from cards that a person approved. A card answers only if it accounts for every word of the question. "For my 8-year-old" sends it to full retrieval. [`medicine_card_store.py`](apps/backend/app/services/medicine_card_store.py)
- **Exact terms matter as much as meaning.** Vector search alone confuses 40 mg with 240 mg, so it is fused with Spanish full-text search and reranked. [`apps/backend/app/services`](apps/backend/app/services)
- **The cache knows its sources.** A cached answer is dropped when any leaflet it cites is replaced, and pregnancy or pediatric questions never use it.

## Results

| What was measured | Before | After |
| --- | ---: | ---: |
| Right page ranked first (MRR, 18 questions) | 0.620 vector only | **0.941** hybrid + rerank |
| Table cells matched to the right header (10 cases) | 60% | **100%** |
| Median latency for a common fact (11 cases) | 2,688 ms | **389 ms** with reviewed cards |
| Urgent messages escalated (18 synthetic cases) | n/a | **5 of 5**, no false alarms |
| Unsupported claims caught (13 claims) | n/a | **100%** |

The datasets are small and hand-built: they catch regressions, they do not prove clinical accuracy. Full tables and commands are in [docs/benchmarks.md](docs/benchmarks.md).

## How it works

```mermaid
flowchart TD
    Q[Question] --> T{Safety triage}
    T -->|Possible emergency| E[Emergency numbers<br/>no LLM call]
    T -->|Everything else| K{Reviewed card<br/>or cached answer?}
    K -->|Yes| A
    K -->|No| R[Hybrid search<br/>pgvector + Spanish full text]
    R --> RR[Bedrock rerank]
    RR --> G[Nova Lite writes the answer<br/>with page citations]
    G --> A[Answer streams to the user]
    A --> V[Judge model checks<br/>each claim against its page]
    V --> F[Problems go to a review queue<br/>and become new eval cases]
```

It also answers in **Southern Quechua** and plain Spanish, identifies a medicine from a **photo of its box**, takes voice questions, and exposes the same data to other agents through an **MCP server**. See [features by screen](docs/features.md).

**Stack:** Next.js 16, React, Tailwind and the AI SDK. FastAPI and LangChain. Postgres with pgvector on Supabase. AWS Bedrock for embeddings, generation and reranking. RAGAS for evaluation.

## Run it

**Demo mode** needs only Node and pnpm:

```bash
cd apps/frontend
pnpm install --frozen-lockfile
NEXT_PUBLIC_DEMO_MODE=1 pnpm dev
```

Open <http://localhost:3000>.

<details>
<summary><strong>Full stack</strong> (Supabase and AWS Bedrock)</summary>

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
   Compose passes through `AWS_PROFILE` when set. For a local profile, mount its configuration and credentials read-only at `/home/appuser/.aws` in the container.

</details>

## Repository

| Path | Contents |
| --- | --- |
| [apps/frontend](apps/frontend/README.md) | Next.js workspace, PDF citation viewer, evaluation dashboard, demo recordings |
| [apps/backend](apps/backend/README.md) | FastAPI service: retrieval, safety, verification, cache, ingestion and MCP server |
| [apps/backend/evals](apps/backend/evals) | Datasets behind each benchmark |
| [apps/backend/migrations](apps/backend/migrations) | SQL migrations for search, evaluation, cache and cards |
