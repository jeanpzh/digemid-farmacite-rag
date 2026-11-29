# Frontend UX audit

Scope: `apps/frontend` (Next.js 16, AI SDK chat, shadcn/base-ui, Tailwind v4) as of `origin/master` @ `84516a9` (content-identical to `0e60c6d`; rebased onto `823d340`, which adds no frontend changes).

## How this was reviewed

- I read every route and workspace component: `/chat`, `/medicines`, `/sources`, `/evals`, `/settings`, the composer, the message list, the evidence panel, and the PDF viewer.
- I could not run the real backend (Supabase and AWS credentials). Chat screens were reviewed live against a fixture backend. It replays the exact AI SDK UI message stream that `apps/backend/app/adapters/vercel_ai_stream.py` emits (`start`, `data-status`, `data-safety`, `data-citation`, `data-comparison`, `text-*`, `data-metrics`, `finish`). It also serves `/evaluations/verify-citations` and a 2-page PDF.
- Claim offsets in the fixture are computed the way `citation_verifier.extract_claim_spans` computes them: spans into the trimmed answer, including the `[Sx]` labels.
- Viewports: 1440×900 desktop, 900×1000 tablet, and 375×812 mobile, each in light and dark.
- These pages were only read in code, not seen with data: `/medicines`, `/sources`, `/evals`, `/settings`. Their endpoints were not mocked, so only their error states were visible.
- Baseline state of `master`:
  - `pnpm build` passes.
  - `pnpm lint` **fails**: 18 errors and 13 warnings. All the errors are in vendored `components/ai-elements/*`, plus `components/ui/carousel.tsx` and `hooks/use-mobile.ts`.

## 1. Feature coverage: backend capability vs. UI

| Backend feature | Where in UI | State |
| --- | --- | --- |
| Claim-level citation verification (`/evaluations/verify-citations`) | Collapsed panel under the answer (`chat-message-list.tsx` `CitationVerificationBadge`) | **Contradicted by the header.** `AssistantParts` titles every answer with citations "Respuesta verificada" and shows a green-ish "Verificado" chip (`chat-message-list.tsx:231-244`). This holds while verification is still running, when it failed, and when the verifier flagged claims. The heading even says "Respuesta verificada" for answers with zero citations. Flagged claims are never marked in the answer text. The reader has to expand a collapsed row and match claims by eye. |
| Safety triage / emergency routing (`data-safety`) | `SafetyTriageBanner` | Visible, but weak where it matters:<br>- It renders *below* the "Orientación de emergencia" heading.<br>- The message is 12px muted text.<br>- Emergency numbers are static `<span>`s, so you can't tap to call on a phone.<br>- A "0 fuentes encontradas" reasoning row sits above it.<br>- A cost/latency bar and "Reportar problema" follow, the same as for any answer. |
| Citations + PDF evidence | Inline `[n]` buttons, source list, right panel with PDF | Good on desktop. Problems:<br>- **Broken at 768–1023px.** The desktop panel is `hidden lg:grid` (`sources-panel.tsx:306`), but the mobile Sheet only opens when `useIsMobile()` (<768px) is true (`sources-panel.tsx:326`). On a tablet or a narrow laptop window, clicking a citation does nothing visible.<br>- **Mobile PDF overflows.** `PAGE_WIDTH = 480` is fixed (`pdf-preview.tsx:27`), so at 375px the page is clipped on the left and the toolbar overflows.<br>- **The quoted passage (`citation.excerpt`) is never shown as text** unless the PDF fails to load. The only cue is word-level `<mark>` highlights, which scatter across the page. |
| Side-by-side comparison (`data-comparison`) | `ComparisonTableCard` | Solid: status per cell, cited page chips, and source-mode badges. On mobile it relies on horizontal scroll (`min-w-[540px]`) with no affordance. |
| Medicine cards fast-path (`answer_source: medicine_card`) | 10px pill inside the metrics bar | Under-exposed. The most trustworthy answer type (pharmacist-reviewed card) looks the same as RAG, apart from a tiny chip among latency numbers. |
| Quechua / plain language | Composer toggle; 10px pills in the metrics bar | The toggle works, but the language buttons have no `aria-pressed`. The answer's language and reading level are only shown in the metrics bar. |
| Photo identification | Composer camera button + confirm flow | Functional. The dismiss button on the error alert has no accessible name (`chat-composer.tsx:207`). Icons are not `aria-hidden`. |
| Feedback to golden cases | "Reportar problema" + reason chips | Works. Reason chips are toggle buttons without `aria-pressed`. The textarea has no label. There is no positive signal (thumbs-up). |
| Per-answer cost/latency (`data-metrics`) | `TurnMetricsBar` | Detailed and accessible (`aria-expanded`). It is placed *above* the verification result, so operator telemetry outranks the trust signal. |
| Semantic cache | Chip in the metrics bar | Fine for operators. |
| RAGAS live eval | Header toggle + badge | Fine. "RAGAS ON/OFF" is jargon for pharmacy users. |
| Source library staging/publish | `/sources` | Read in code only. Upload, retry, and publish exist. |
| Medicine card review workflow | `/medicines` | Read in code only. The page is 887 lines in one client component. |

## 2. UX quality findings

### Evidence and trust
- **E1. False "verified" signal.** See above (`chat-message-list.tsx:229-244`). This is the single most important issue, because the product's value is trustworthy citations.
- **E2. Flags are not anchored in the answer.** The verifier returns `start`/`end` offsets per claim (`lib/validation/citation-verification.ts`), but the UI ignores them.
- **E3. The passage is not shown as text** in the evidence panel. Readers can't confirm the quote without parsing a PDF render (`sources-panel.tsx` `SourceContent`, `pdf-preview.tsx` `PreviewFallback` only).
- **E4. Order below the answer:** metrics → verification → RAGAS → feedback → sources. The trust signals (verification and sources) should come before telemetry.

### Safety
- **S1.** For urgent triage the banner should be the first element, with large tappable `tel:` links.
- **S2.** On a safety answer, drop the retrieval reasoning row ("0 fuentes encontradas"). It adds noise.

### Responsive / mobile
- **M1. Tablet evidence panel is unreachable** (768–1023px). See above.
- **M2. Fixed PDF width** overflows on phones.
- **M3. The 80px icon rail is always visible** (`workspace-sidebar.tsx` `w-20`). At 375px it takes 21% of the width. The composer placeholder wraps onto 6 lines, and the breadcrumb truncates to "Pa…".
- **M4.** The comparison table needs a "scroll" hint or a stacked layout below `sm`.

### Accessibility
- **A1. Toggle buttons don't expose their state.** Language (`chat-composer.tsx:425-460`) and feedback reasons lack `aria-pressed`.
- **A2. Icon-only buttons without a name:** photo-error dismiss (`chat-composer.tsx:207`).
- **A3. No `prefers-reduced-motion` handling.** Hover translate, pulse, and scale-on-press run everywhere (`chat-welcome.tsx`, `sources-panel.tsx`, `chat-composer.tsx`). Only `source-details.tsx:128` uses `motion-safe:`.
- **A4. `/chat` has no `<h1>`.** The page's only headings are per-answer `<h2>`s. Other routes do have an `<h1>`.
- **A5. Citation markers don't say what they cite.** The accessible name is "Abrir fuente S2", with no file or page. It also doesn't say whether the claim was flagged.
- **A6. Contrast** (computed against the tokens in `app/globals.css`):
  - `--brand-accent #8e897b` on `--background #f3f0e8` is **3.1:1**. It is used as small text, for example the "EVIDENCIA 01 DE 03" label and the citation numbers in the source list.
  - `--muted-foreground #726e62` on `--card #eee9dd` is **4.2:1**. That is below AA for the many 10–11px labels.
  - `--destructive` in light mode is `#8e897b` (grey), so error alerts using `text-destructive` aren't red.
- **A7.** Many 10–11px labels (`text-[10px]`, `text-[10.5px]`) across the chat.

### Visual consistency / code health
- **V1. Ad-hoc state colors.** Each component picks its own Tailwind palette for states: emerald, amber, rose, sky, indigo, violet, teal. There are no semantic tokens like `--success`, `--warning`, or `--danger`.
- **V2. Dead code inflates the repo and lint.**
  - About 38 of the 47 files in `components/ai-elements/` are never imported (persona, jsx-preview, speech-input, canvas, …), and neither are most of `components/query/*`.
  - They also pull in dependencies like `@rive-app/react-webgl2`, `@xyflow/react`, `media-chrome`, and `react-jsx-parser`. These are tree-shaken from routes, but they still cost install time and lint noise.
- **V3. Duplicate effect code.** `chat-page.tsx` has two copies of the "find prior question, post, store state" effect (verification and RAGAS), and `chat-message-list.tsx` re-derives the prior question a third way.
- **V4.** `reveal-on-load` is referenced in `chat-message-list.tsx:93` but defined nowhere.

## 3. Prioritized ideas

Impact: H/M/L. Effort: S (< ½ day) / M (½–2 days) / L (> 2 days).

| # | Idea | Impact | Effort | Grounding |
| --- | --- | --- | --- | --- |
| 1 | **Honest verification status.** The heading and chip derive from the verification state: checking, verified, N claims to review, not verified, or no sources. | H | S | E1, `chat-message-list.tsx:229-244` |
| 2 | **Inline claim flags.** Mark the specific `[Sx]` markers whose claim the verifier flagged (offset-mapped). Open the verification panel to flagged claims automatically. | H | M | E2 |
| 3 | **Emergency-first safety layout.** Banner on top, `tel:` links with ≥44px targets, readable message, no "0 fuentes" row. | H | S | S1, S2 |
| 4 | **Fix the tablet evidence panel.** Use the Sheet for every viewport below `lg`. | H | S | M1 |
| 5 | **Show the cited passage** as a quote in the evidence panel, and make the PDF width responsive. | H | S | E3, M2 |
| 6 | **Accessibility pass:** `aria-pressed`, labels, reduced motion, chat `<h1>`, descriptive citation names. | M | S | A1–A5 |
| 7 | **Reorder trust above telemetry.** Put verification and sources before the metrics bar. Surface answer provenance (reviewed card, Quechua, plain language, cache) next to the heading. | M | S | E4, medicine-card row |
| 8 | **Mobile shell.** Collapse the icon rail into a top bar below `md`. | M | M | M3 |
| 9 | **Semantic state tokens** (`--success/--warning/--danger`) with AA-checked values. Fix `--destructive` and `--brand-accent` small-text contrast. | M | M | A6, V1 |
| 10 | **Prune unused vendored `ai-elements` and `components/query`.** Also drop the dependencies only they use. | M | S | V2 |
| 11 | **Comparison table on mobile.** Stack cells per product below `sm`, or add a scroll shadow hint. | M | S | M4 |
| 12 | **Extract one `useTurnPostprocess` hook** for verification and RAGAS. Memoize prior-question lookup. | L | S | V3 |
| 13 | **Positive feedback (👍)** and a labelled comment field. | L | S | feedback row |
| 14 | **Split `medicines-page.tsx`** (887 lines) and `evals-page.tsx` into route-level server shells with client islands. | L | L | V2 |
| 15 | **Plain-language "¿Qué significa?" glossary** on hover for terms such as *contraindicación* and *posología*. | L | M | product |

## 4. Implemented in this branch

See the commits on `feat/frontend-ux` and the "Implementation notes" section below.

## 5. Follow-ups (not done here)

- **Backend:** none needed for ideas 1–8.
  - Item 2 would be more precise if the verifier also returned per-marker offsets, or the claim's index in the rendered answer. Today the UI maps markers by character offset into the trimmed answer and skips the inline flag whenever the span does not contain the label.
- **Ideas 9–15** above.
- **Lint baseline:**
  - The vendored `components/ai-elements/*` files violate the React Compiler lint rules (`react-hooks/refs`, `set-state-in-effect`, `immutability`, `static-components`). This branch turns those four rules off for that directory only.
  - The proper fix is idea 10: delete the unused files and upstream-patch the used ones.

## Implementation notes

Ideas 1–8 are implemented on `feat/frontend-ux`. The semantic status tokens (idea 9) are not part of this branch, so the new amber and rose states still use raw Tailwind palette classes.

An ambiguous medicine-card lookup (`chat.py`, `card_result.status == "ambiguous"`) replies with a clarifying question, `answer_source: medicine_card` and no citations. The header reads "Precise la presentación" there and shows no "Sin fuentes oficiales" chip, because it is a question, not an unsourced answer.

| Idea | Commit | Files |
| --- | --- | --- |
| Lint baseline | `chore(frontend): make pnpm lint pass…` | `eslint.config.mjs`, `hooks/use-media-query.ts` (new), `hooks/use-mobile.ts`, `components/ui/carousel.tsx` |
| 1, 2, 7 | `feat(chat): honest verification status and inline claim flags` | `lib/verification-status.ts` (+ test), `lib/citation-markdown.ts`, `components/workspace/citation-part.tsx`, `markdown-citation-response.tsx`, `chat-message-list.tsx` |
| 3 | `feat(chat): emergency-first safety triage layout` | `chat-message-list.tsx` |
| 4, 5 | `fix(evidence): open evidence below lg, quote the cited passage, fit PDF` | `sources-panel.tsx`, `components/query/pdf-preview.tsx` |
| 6 | `fix(a11y): expose toggle state, label controls, honor reduced motion` | `chat-composer.tsx`, `chat-message-list.tsx`, `chat-page.tsx`, `app/globals.css` |
| 8 | `feat(shell): top navigation bar on phones` | `workspace-shell.tsx`, `workspace-sidebar.tsx`, `theme-toggle.tsx`, `chat-page.tsx`, `chat-composer.tsx`, `evals-page.tsx` |

Notes:

- **How inline flags work.** `annotateFlaggedMarkers` rewrites a marker `[Sx]` that sits inside a flagged claim's `[start, end)` span to `[Sx!i]`, where `i` is the claim index. The remark plugin turns that into a `#citation-Sx!i` link, and `CitationPart` renders it amber, with the verdict in its accessible name and tooltip.
  - A marker is only tagged when `answer.slice(start, end)` contains it. If the offsets disagree with the rendered text, the inline flag is skipped; the panel still lists the claim.
  - Unit tests: `lib/verification-status.test.ts`.
- **Tests.** There is no test runner script in `package.json`. The `lib/*.test.ts` files use `node:test` with extensionless imports. I ran them by copying them to a temp directory with `.ts` import suffixes and using `node --experimental-strip-types --test`:
  - The new tests pass.
  - `workspace-view-model.test.ts` already fails 2 cases on `master`; I did not touch it.
  - Adding a `test` script (for example `tsx --test`) is a follow-up.
- **`next dev` side effect.** It writes `apps/frontend/AGENTS.md` and `CLAUDE.md` on start. They are not committed.
