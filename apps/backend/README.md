# Backend

FastAPI service for cited RAG over DIGEMID PDFs. See the [root README](../../README.md) for full-stack setup.

## Run

From `apps/backend`:

```bash
uv sync --frozen
uv run uvicorn app.main:app --reload
```

Listens on `http://localhost:8000`. Verify with `curl -fsS http://localhost:8000/api/v1/health`.

## API

- `GET /api/v1/health` — liveness check.
- `POST /api/v1/chat` — accepts the current user message + up to 6 prior text turns; streams AI SDK data events (retrieval status, citations, answer deltas).

## Code Map

| Path | Responsibility |
| --- | --- |
| `app/routers/chat.py` | Chat endpoint & stream wiring |
| `app/adapters/` | Request normalization & AI SDK stream encoding |
| `app/infraestructure/embeddings.py` | Embedding factory (`bedrock` or `ollama`) |
| `app/infraestructure/llm.py` | Chat & router LLM factories (`bedrock`, `groq`, or `ollama`) |
| `app/services/query_router.py` | Structured LLM router (`QueryRoute`: standalone query, medicines, intent) |
| `app/services/_multiquery_retriever.py` | Deterministic 1-search + capped adaptive expansion policy |
| `app/services/chat.py` | Retrieval, citations & answer streaming orchestration |
| `app/services/vector_retriever.py` | `pgvector` search & TTL-cached collection metadata enrichment |
| `app/services/langchain_indexer.py` | PDF parsing, chunking, embeddings & vector writes |
| `app/scripts/` | Ingestion, indexing & reindex CLIs |
| `app/settings.py` | Pydantic runtime config & fail-fast validation |

## Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `SUPABASE_DB_URL` | *(required)* | PostgreSQL connection string |
| `CHAT_PROVIDER` | `groq` | `bedrock`, `groq`, or `ollama` |
| `GROQ_API_KEY` | — | Required when chat or router uses `groq` |
| `MODEL_NAME` | `qwen/qwen3.6-27b` | Chat model ID (e.g., `us.amazon.nova-lite-v1:0` on Bedrock) |
| `ROUTER_PROVIDER` | *(inherits `CHAT_PROVIDER`)* | `bedrock`, `groq`, or `ollama` |
| `ROUTER_MODEL_NAME` | `us.amazon.nova-micro-v1:0` | Fast structured router model ID |
| `EMBEDDING_PROVIDER` | `bedrock` | `bedrock` or `ollama` |
| `EMBEDDING_MODEL` | `amazon.titan-embed-text-v2:0` | Embedding model ID |
| `EMBEDDING_DIMENSION` | `1024` | Must match `rag.langchain_embeddings` (`vector(1024)`) |
| `AWS_REGION` | `us-east-2` | Required when embeddings, chat, or router uses `bedrock` |
| `AWS_PROFILE` | — | Local AWS profile; omit in prod to use IAM role |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Used when provider is `ollama` |
| `VECTOR_COLLECTION` | `digemid` | `pgvector` collection name |
| `RETRIEVAL_MAX_DISTANCE` | `0.7` | Max cosine distance |
| `RETRIEVAL_MIN_RESULTS` | `3` | Min passing hits before adaptive expansion triggers |
| `RETRIEVAL_MAX_RESULTS` | `12` | Max returned chunks |
| `RETRIEVAL_EXPANSION_MAX_QUERIES` | `3` | Hard cap on targeted expansion queries (1 DB pool wave) |
| `MCP_QUERY_ROUTING` | `direct` | `direct` searches the supplied standalone query once. `routed` enables query rewriting and adaptive expansion for MCP. Both use the configured retrieval mode. |
| `METADATA_CACHE_TTL_SECONDS` | `300` | In-memory TTL cache for preloaded `rag.documents` metadata |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed origins |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Reverse-proxy subnet in production |
| `LANGSMITH_TRACING` | `false` | Set `true` + `LANGSMITH_API_KEY` for nested traces |

> Changing embedding dimensions requires a schema migration and a full reindex.

## Retrieval Performance

Measured against Supabase `pgvector` (44 DIGEMID PDFs, 1,869 `vector(1024)` chunks) and AWS Bedrock (`us-east-2`):

| Stage | Before (always-expand 6 queries) | After (Bedrock router + adaptive + HNSW + cache) |
| --- | ---: | ---: |
| Postgres vector scan (`EXPLAIN ANALYZE`) | `227.3 ms` *(Seq Scan)* | **`3.95 ms`** *(HNSW Index Scan, **57× faster**)* |
| Metadata enrichment (`enrich_documents`) | `213.6 ms` | **`0.0 ms`** *(collection preload TTL cache)* |
| Total retrieval (over ~103 ms WAN RTT) | `1,942.7 ms` | **`838–848 ms`** *(**2.3× faster**)* |
| Bedrock answer streaming TTFT (`us.amazon.nova-lite-v1:0`) | — | **`208.8 ms`** |

> Note: `migrations/005_hnsw_cosine_index.sql` creates a table-wide HNSW index (`vector_cosine_ops`). If multiple large collections are added later, switch to partial HNSW indexes per collection or enable `hnsw.iterative_scan` to avoid post-filter recall starvation.

## Data Pipeline

```bash
uv run ingest-digemid                     # Download DIGEMID PDFs & index pending docs
uv run python -m app.scripts.index_to_rag # Index pending docs only
uv run reindex-embeddings --yes           # Clear collection vectors & mark docs pending
```

## Tests

```bash
uv run pytest -q
```

Keep `uv.lock` in sync with `pyproject.toml` (Docker builds use `uv sync --frozen`).

## Source library

Apply `migrations/007_document_library.sql` before upgrading the backend. Set
`SOURCE_LIBRARY_ENABLED=true` on the private preview to enable the source
library and its background worker. The preview uses tailnet access for the
upload, retry, and publication actions.

New PDFs enter review and are indexed in a staging collection. Publishing
makes the selected document available to chat. Approving a replacement swaps
only those two document versions in one transaction. A new upload or retry
does not need the `reindex-embeddings` command.

## Spanish voice

Enable `VOICE_ENABLED=true` for microphone dictation and on-demand answer playback.
The composer shows the transcript for correction before the user sends it through
`POST /api/v1/chat`. Playback of cited answers waits for claim verification and
is unavailable when the report has alerts, unchecked claims, or an error.
Urgent responses start with the emergency guidance and phone numbers.
The microphone requires HTTPS or localhost. Quechua responses have no audio
playback, and dictation supports Spanish.

| Variable | Default | Notes |
| --- | --- | --- |
| `VOICE_ENABLED` | `false` | Enable both speech endpoints |
| `VOICE_AWS_REGION` | `us-east-1` | Region for Transcribe, its optional vocabulary, and Polly |
| `VOICE_TRANSCRIBE_LANGUAGE` | `es-US` | `es-US`, `es-ES`, or `es-MX` in supported streaming Regions |
| `VOICE_POLLY_VOICE_ID` | `Lupe` | `Lupe` or `Pedro` (US), `Mia` or `Andres` (Mexico), `Lucia` or `Sergio` (Spain), or `Carlos` (US, generative only) |
| `VOICE_POLLY_ENGINE` | `neural` | `neural` or `generative`. Check voice and Region support before changing. |
| `VOICE_CUSTOM_VOCABULARY` | empty | Optional Transcribe vocabulary in `READY` state with the same language and Region |
| `VOICE_MAX_RECORDING_SECONDS` | `20` | Range 1–30 s. The default limit is 640,044 bytes including the WAV header. |
| `VOICE_MAX_SPEECH_CHARS` | `12000` | Range 3,000–24,000 characters per answer before normalization |

`GET /api/v1/voice/status` exposes feature availability and the recording limit.
`POST /api/v1/voice/transcribe` accepts a raw `audio/wav` body with mono 16 kHz,
16-bit PCM and a 44-byte WAV header. The backend validates the body in memory,
then sends the PCM to Transcribe over a SigV4 WebSocket in 100 ms frames and
returns the final segments as `{"transcript":"…"}`. Allow outbound TCP 8443 to
the Transcribe streaming endpoint and TCP 443 to Polly. The Python streaming
SDK's CRT version conflicts with the project's Botocore CRT pin. The integration
uses the documented WebSocket protocol and Botocore's SigV4 query signer.
[Transcribe streaming formats](https://docs.aws.amazon.com/transcribe/latest/dg/streaming.html),
[WebSocket protocol](https://docs.aws.amazon.com/transcribe/latest/dg/streaming-setting-up.html),
[Python SDK v4](https://docs.aws.amazon.com/sdk-for-python/v4/reference/clients/transcribe-streaming/),
[supported languages](https://docs.aws.amazon.com/transcribe/latest/dg/supported-languages.html).

`POST /api/v1/voice/speak` accepts `{"text":"…","urgent":false}` and streams
`audio/pcm` (signed 16-bit little-endian, mono, 16 kHz). It removes citation
markers from speech, expands dose notation, and reads ambiguous numeric
separators aloud with a prompt to check the written answer. Plain-text requests
are capped at 2,500 characters per Polly call, within the API allowance of
3,000 billed and 6,000 total characters. SSML support varies by engine.
[Polly voices](https://docs.aws.amazon.com/polly/latest/dg/available-voices.html),
[neural Regions](https://docs.aws.amazon.com/polly/latest/dg/neural-voices.html),
[generative Regions](https://docs.aws.amazon.com/polly/latest/dg/generative-voices.html),
[Polly quotas](https://docs.aws.amazon.com/polly/latest/dg/limits.html),
[SSML support](https://docs.aws.amazon.com/polly/latest/dg/supportedtags.html).

Each voice POST has the same 10 requests per minute per IP limit as chat.
Application voice logs contain stage durations, time to first Polly audio byte,
and transcript length and a hash prefix. Audio is processed in memory. Configure
any ingress proxy to avoid temporary-file buffering for uploads and to forward
Polly chunks as they arrive. Disable request-body and wire-level logging for
voice traffic. AWS Organizations supports a service-improvement content opt-out
for both services. [AWS AI services opt-out policies](https://docs.aws.amazon.com/organizations/latest/userguide/orgs_manage_policies_ai-opt-out_all.html).

### AWS permissions and vocabulary setup

The runtime identity from `AWS_PROFILE` or an IAM role needs
`transcribe:StartStreamTranscriptionWebSocket` and `polly:SynthesizeSpeech`
with `Resource: "*"`. The runtime needs only these two speech permissions.
[Transcribe IAM actions](https://docs.aws.amazon.com/service-authorization/latest/reference/list_transcribe.html),
[Polly IAM permissions](https://docs.aws.amazon.com/polly/latest/dg/api-permissions-reference.html).

Custom vocabulary is optional. From `apps/backend`, generate it using the
configured database and collection. The generator reads reviewed cards tied to
current published document revisions and falls back to published filenames when
a reviewed card is unavailable. Inspect the generated terms before uploading.

```bash
uv run voice-vocabulary build digemid-vocabulary.txt
aws s3 cp digemid-vocabulary.txt s3://YOUR-BUCKET/transcribe/digemid-vocabulary.txt --region us-east-1
uv run voice-vocabulary register --name digemid-es-us --s3-uri s3://YOUR-BUCKET/transcribe/digemid-vocabulary.txt
uv run voice-vocabulary status --name digemid-es-us
```

Use an existing bucket in `VOICE_AWS_REGION`. The operator needs
`s3:PutObject` and `s3:GetObject` on the vocabulary object and
`transcribe:CreateVocabulary`, `transcribe:UpdateVocabulary`, and
`transcribe:GetVocabulary` for vocabulary management. Add `--update` to replace
an existing vocabulary. Set `VOICE_CUSTOM_VOCABULARY=digemid-es-us` after the
status reports `READY`. Use the same `VOICE_TRANSCRIBE_LANGUAGE` for registration
and transcription. To reproduce the [small checked-in seed](evals/digemid_voice_vocabulary.txt)
from benchmark filenames without querying Supabase, run
`uv run voice-vocabulary build digemid-vocabulary.txt --benchmark-seed`.
[Custom vocabulary table format](https://docs.aws.amazon.com/transcribe/latest/dg/custom-vocabulary-create-table.html),
[CreateVocabulary](https://docs.aws.amazon.com/transcribe/latest/APIReference/API_CreateVocabulary.html).

### Voice benchmark

With AWS credentials and a registered vocabulary, run
`uv run benchmark-voice --vocabulary digemid-es-us`. The script synthesizes
Spanish questions once and transcribes identical clips with and without the
vocabulary. It reports word error rate, medicine-name accuracy, p50/p95
transcription and Polly time to first audio byte, and emergency recall against
the chat triage service's rules and fallback. It exits nonzero if an emergency
case fails in either condition. No database connection is needed for this
benchmark. Synthetic Polly audio is optimistic compared with recordings from
real users with different accents, microphones and background noise.
