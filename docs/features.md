# Features by screen

| Route | Capabilities |
| --- | --- |
| `/chat` | Cited streaming Q&A, **Quechua Sureño (Cusco-Collao) & plain-language mode** (cross-lingual clinical Spanish rewrite + plain-Spanish toggle + verified Spanish clinical reference), **medicine box photo identification** (EXIF-stripped Bedrock Nova Lite vision -> editable confirmation -> cited leaflet Q&A), inline PDF page preview, side-by-side cited medicine comparison tables (`data-comparison`), urgent/caution safety banners, collapsible per-turn latency/token/USD cost bar (`Ficha verificada` / `Comparación verificada` / `Quechua Sureño` / `Lenguaje sencillo` / `Caché exacta` / `Caché semántica` badges), async per-claim citation verification with clickable source links, opt-in live RAGAS toggle, and thumbs-down problem reporting. |
| `/medicines` | Structured per-medicine cards keyed by presentation (active ingredient, formulation, strength, population, units, clinical qualifiers, verbatim excerpt & exact PDF page) with 1-click Bedrock candidate extraction, human review/approval workflow, automatic stale invalidation on source replacement, and a side-by-side **Comparar lado a lado** picker. |
| `/evals` | RAGAS run history & deltas (`Faithfulness`, `Context Precision`, `Context Recall`, `Response Relevancy`, `Refusal`, `p95` retrieval) plus the **Cola de feedback** reviewer tab (PII redaction, duplicate merging, 1-click live RAGAS replay, isolated `regression_feedback` JSON export). |
| `/sources` | Published DIGEMID document library with layout-aware PDF table parsing (`pdfplumber`), upload, staging, version replacement, and transactional cache invalidation on publish. |
| `/settings` | Light/dark theme, active models, PDF parser (`pdfplumber-layout-tables-v1`), retrieval mode (`vector` / `hybrid` / `hybrid_rerank`), and an A/B **Modo de prueba** runner against the DIGEMID golden set. |

---

Spanish voice dictation and playback can be enabled in the [backend voice settings](../apps/backend/README.md#spanish-voice).
