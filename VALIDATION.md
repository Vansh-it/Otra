# Verification record

Every result below was produced by running the command in this working tree.
Every number is copied from command output; nothing is inferred from the
existence of a file.

- 2026-10-30 — keyless pipeline, snapshot publication, frontend integration.
- 2026-10-31 (a) — FRED activation with a locally configured key, plus the
  fixes that live data exposed.
- 2026-10-31 (b) — monthly CPI and monthly fed funds series, partial-refresh
  publication, and the payload/alignment defects the new data exposed.
- 2026-11-09 (a) — AI runtime (`otra_ai`), Explain This / speech / research chat
  integration, and the zero-credential behaviour of every AI endpoint.
- 2026-11-09 (b) — AI Brain / research-chat repair: honest readiness, shared
  NVIDIA key, provider probe, overview grounding, history-budget fixes, and an
  end-to-end run against a local OpenAI-compatible stub.
- 2026-11-09 (c) — live NVIDIA NIM activation with owner-supplied keys, real
  streamed chat and Explain answers, and the prompt fix that the numeric guard
  required.
- 2026-11-20 — whole-project audit: responsive Times tables, single `h1`,
  archive chart gating, snapshot payload split, lazy search, complete archive
  search coverage, and Chronoscape/date-link consistency.

## Gates (2026-11-20, final project audit)

These counts supersede the frontend build, test and browser rows in the
sections below. The AI-provider results are retained as historical records and
were not re-run in this pass.

| Gate | Command | Result |
|---|---|---|
| Production build | `npm run build` | **321 pages**, exit 0 |
| Frontend tests | `npm test` | **80 passed**, 0 failed |
| Backend tests | `python -m pytest -o addopts=""` (in `backend/`) | **525 passed**, 1 warning, exit 0 |
| Type checking | `npm run typecheck` | 0 errors, 0 warnings |
| Linting | `npm run lint` | clean, exit 0 |
| Browser: route sweep | `node tests/live-walkthrough.mjs` (needs `npm run preview`) | **34 routes × 6 desktop widths**, all checks pass, no overflow, no console/page errors |
| Browser: hydration | `node tests/hydration-check.mjs` | **41 of 41 checks** pass |
| Browser: responsive gate | `node tests/gate-check.mjs` | **4 of 4 widths** pass |
| Browser: interactions | `node tests/deep-interactions.mjs` | **10 of 10 pass**; no console/page errors |
| Static HTML crawl | `node .tmp/audit-html.mjs` | **321 pages**, 11,506 internal references, 389 distinct targets, **0 missing**, **0 duplicate-ID pages**, **0 heading problems** |
| Search index | static crawl of `dist/search-index.json` | **129 entries**, 0 invalid targets; includes all 23 archive-only dossiers and the archive landing page |
| Client payload | build inspection | homepage **42,613 B / 13,942 B gzip**; search index **22,074 B / 6,235 B gzip**, fetched only when search opens; full snapshot absent from page HTML and client chunks; markets chunk 571,065 B is route-restricted |

Fixes verified in this pass: Data Desk stacks into labelled records below 820 px;
top-story decks render once; the archive GDP chart only appears when the year
is inside the series; every HTML page has exactly one `h1`; Chronoscape range and
copy derive from its 13-event 1929–2023 dataset; the archive's current-year link
uses the dataset year; search includes the 23 archive dossiers that are not in
the core history set; the ignored `frame-ancestors` directive was removed from
the meta CSP so the browser console is clean, while `X-Frame-Options: DENY`
remains the clickjacking control in `public/_headers` and at the proxy. Mobile
checks at 390 px covered 16 Times route templates with no page overflow, one
`h1`, no console errors and no desktop gate.

Not verified in this pass: hosted/deployed behaviour, scheduler activation,
live AI-provider calls, and any external publication. No commit, push or deploy
was performed.

## Gates (2026-11-09 (c), live NVIDIA activation)

Counts here supersede the (b) table below. Everything was run in this tree.

| Gate | Command | Result |
|---|---|---|
| Provider entitlement | `python -m otra_ai.probe --live` | `nemotron_bolt`, `mistral_large`, `step_preview` **`ok`**; `gpt_oss` and `muse_glimmer` `timeout` at the 25 s probe budget |
| Slow-model timing | direct `POST /chat/completions` | `nemotron_bolt` 0.55–0.68 s to first byte; `step_preview` 30.5 s; `muse_glimmer` 62 s for 64 tokens; `gpt_oss` returned no body within 120 s |
| Readiness | `GET /readyz`, `GET /api/v1/ai/status` | `200 ready`, `providers_configured: 5`, `chat_ready: true`, snapshot 60 series |
| Live chat | `POST /api/v1/ai/chat` (route `/research`), 3 consecutive runs | 65–67 `delta`, no `error` event, 1.4–2.3 s; answered by `nemotron_bolt` from the overview context |
| Grounding check | same SSE body | quoted `3.71725` % CPI (2026-09-30) and `3.88` % DFF (2026-10-31), both exactly the snapshot values |
| Follow-up | live SSE with 3 prior messages | 98 `delta`, no `error` event, 4 turns in the UI |
| Explain audiences | live `POST /api/v1/ai/explain`, all three audiences ×2 | 6/6 valid: `nemotron_bolt`, 3.1–5.8 s, no fallback, distinct audience prompts |
| Numeric guard before fix | direct provider call, teacher/professional | rejected `100`, `2025`, `103.71725`, `0.36423` — invented base-100 index, invented prior-year date, derived figures |
| Numeric guard after fix | same calls, `PROMPT_VERSION 2026-11-09.1` | 0 violations; guard and `AI_STRICT_NUMBERS=true` unchanged |
| Backend tests | `python -m pytest -o addopts=""` | **499 passed**, exit 0 |
| Browser: live research chat | throwaway CDP script against the dev server on `:4173` with the real service | **15/15** checks: status `AI service online`, no "not reachable" notice, composer enabled with input, streamed answer quoting 3.71725 and 3.88, follow-up quoting 4.2, 4 turns, no console/page errors |
| TTS | `POST /api/v1/ai/speech` with no TTS config | `503 tts_unavailable` (unchanged) |

Not verified: `gpt_oss` and `muse_glimmer` answer quality (one never
responded, the other exceeds the request budget), cloud TTS, and long-session
stability under sustained load. One browser run hit a transient upstream stall
(two 35 s timeouts, then `ai_unavailable`); the next run and three consecutive
HTTP runs succeeded, so the failure is upstream latency, not the request path.

## Gates (2026-11-09 (b), AI Brain + research chat)

Counts here supersede the (a) table below. Everything was run in this tree.

| Gate | Command | Result |
|---|---|---|
| Backend tests | `python -m pytest -o addopts=""` (in `backend/`) | **499 passed**, exit 0 |
| AI runtime tests | `python -m pytest tests/test_ai.py -o addopts="" -q` | **40 passed**, exit 0 |
| Frontend tests | `npm test` | **78 passed**, 0 failed |
| Type checking | `npm run typecheck` | 0 errors, 0 warnings (1 pre-existing hint in `eslint.config.js`) |
| Linting | `npm run lint` | clean, exit 0 |
| Production build | `npm run build` | **107 pages**, exit 0 |
| NVIDIA catalog | `GET https://integrate.api.nvidia.com/v1/models` (no key) | **200**, 84 models; all five configured ids present |
| Provider probe | `python -m otra_ai.probe --live` against a local stub | 4 `ok`, 1 deliberate `error`; no key in output |
| Chat + fallback | live SSE to the local stub, route `/research` | `meta` attempt 1, `meta` attempt 2 (`fallback: true`), 6 `delta`, `done` (`latency_ms` 3008) — `gpt_oss` 500 → `mistral_large` |
| Follow-up history | live SSE with 3 prior messages | request carried 4 messages; `done` |
| Explain audiences | live POST for `student` / `teacher` / `professional` | Student + Teacher answered by `nemotron_bolt`, Professional by `mistral_large`; provider received distinct `AUDIENCE:` prompts; context carried the 6 published overview series |
| Overview grounding | `/research` chat prompt | contains `us.cpi_yoy`, `mkt.us10y`, `disinflation`, the dated snapshot timestamp and the "headline overview" note |
| TTS | `POST /api/v1/ai/speech` with no TTS config | `503 tts_unavailable`; browser reported "Audio is unavailable in this browser." |
| Zero-provider readiness | `/readyz`, `/api/v1/ai/status` | `503 degraded`, `reason: no_provider_configured`, `chat_ready: false` |
| Browser: research chat | throwaway CDP script against `npm run preview` on :4174 | 17/17 checks: online chip, streamed answer, follow-up (4 turns), stop mid-stream restored the composer and kept the partial turn, Explain dialog AI-ready for all three audiences, listen control, speech fallback state, no console/page errors |
| Browser: honest no-key state | same harness with the service running and zero keys | chip `AI running · no provider key`; notice names `NVIDIA_API_KEY`; composer disabled |

**Not verified:** no request was sent to NVIDIA NIM or any TTS provider. The
pasted credentials are exposed and were not used; no rotated key, account
entitlement, quota or real model answer was tested. The stub run proves the
code path only. Live activation remains blocked on `NVIDIA_API_KEY`.

## Gates (2026-11-09 (a), AI runtime initial integration)

| Gate | Command | Result |
|---|---|---|
| Backend tests | `python -m pytest` (in `backend/`) | **492 passed**, exit 0 |
| AI runtime tests | `python -m pytest tests/test_ai.py -q` (in `backend/`) | **33 passed**, exit 0 |
| Frontend tests | `npm test` | **72 passed**, 0 failed |
| Type checking | `npm run typecheck` | 0 errors, 0 warnings |
| Linting | `npm run lint` | clean, exit 0 |
| Production build | `npm run build` | **107 pages**, exit 0 |
| AI start with no credentials | `create_app()` through `TestClient` | `healthz` 200 `{"status":"ok"}`; status reports `providers: {}`, 60-series snapshot available; explain `503 ai_unavailable`; speech `503 tts_unavailable`; chat emits SSE `error ai_unavailable` |

Live provider and TTS calls were **not** run: the credentials pasted in the
request are exposed and must be revoked, and no rotated keys or TTS
provider/model/voice were supplied. The smoke test above is the honest
zero-credential result, not a provider success. Once rotated keys are placed in
`backend/.env`, repeat the status/explain/chat/speech calls from
`docs/AI_ARCHITECTURE.md`.

## Gates (2026-11-03)

| Gate | Command | Result |
|---|---|---|
| Backend tests | `pytest` (in `backend/`) | **459 passed**, exit 0 |
| Frontend tests | `npm test` | **72 passed**, 0 failed |
| Type checking | `npm run typecheck` | 0 errors, 0 warnings |
| Linting | `npm run lint` | clean, exit 0 |
| Production build | `npm run build` | **107 pages**, exit 0 |
| Snapshot publication | `otra-pipeline publish` (in `backend/`) | **60 series**, manifest verified, exit 0 |
| Live pipeline (full, with key) | `otra-pipeline --log-level INFO run` | **2026-11-03: 56/56 jobs ok, 88,921 observations, 47 gaps, 0 failures**, exit 0, snapshot published (60 series) |
| Data sync | `npm run data:sync` | manifest verified (`sha256 7d748c5c10e5…`), **60 series copied** |
| Snapshot integrity | `otra-pipeline verify` | `snapshot verified` |
| Operational preflight | `python -m otra.cli doctor` (in `backend/`) | **7 of 7 checks passed**, exit 0 |
| Secret scan | `node scripts/secret-scan.mjs` | clean, exit 0 — 4 synthetic masking fixtures printed as `[allowlisted]` |
| Browser: route sweep | `node tests/live-walkthrough.mjs` (needs `npm run preview`) | **30 routes × 6 widths**, no overflow, no console/page errors, every interaction probe passes |
| Browser: hydration | `node tests/hydration-check.mjs` (needs `npm run preview`) | **41 of 41 checks pass** — the DOM shows the published readings |
| Browser: responsive gate | `node tests/gate-check.mjs` (needs `npm run preview`) | **4 of 4 widths** pass (1024 / 1023 / 900 / 375) |
| Browser: interactions | `node tests/deep-interactions.mjs` (needs `npm run preview`) | **10 of 10 pass** (search, time machine, chronoscape deep link, speech) |
| Python audit | `pip-audit` | `No known vulnerabilities found` |
| Node audit (runtime) | `npm audit --omit=dev` | 3 low (build-time `deepmerge` via `@sveltejs/vite-plugin-svelte`), accepted |
| Node audit (CI gate) | `npm audit --audit-level=high` | 10 findings (3 low, 7 moderate), **exit 0** — nothing at high or critical |
| Key material outside `.env` | grep for the 32-char key across the tree | only `backend/.env` (ignored); not in the snapshot, `src/data/generated/`, `dist/` or logs |
| `.env` handling | `git check-ignore -v backend/.env` | ignored by `.gitignore:2`; no `.env` tracked |
| Whitespace | `git diff --check` | clean, exit 0 |

The four browser harnesses are plain-Node CDP scripts: the repository does not
carry Playwright or Puppeteer, and none was installed for this pass. They drive
the built site through headless Chrome against `npm run preview` on port 4173.

The key is read through the project's settings loader (`backend/.env`) and is
redacted in logs as `api_key=%5BREDACTED%5D`. It was never passed on a command
line or written to any tracked file.

## FRED ingestion actually executed

Six FRED jobs ran against the live API in the full pipeline run above.

| Job | FRED id | Observed | Coverage | Unit | Native frequency |
|---|---|---|---|---|---|
| `fred_dff` | `DFF` | 26,420 | 1954-07-01 → 2026-10-30 | % | daily |
| `fred_dcoilwtico` | `DCOILWTICO` | 10,649 | 1986-01-02 → 2026-10-27 | USD/bbl | daily |
| `fred_dtwexbgs` | `DTWEXBGS` | 5,435 | 2006-01-02 → 2026-10-30 | index | daily |
| `fred_m2sl` | `M2SL` | 813 | 1959-01 → 2026-09 | USD billions | monthly |
| `fred_fedfunds` | `FEDFUNDS` | 868 | 1954-07 → 2026-10 | % | monthly |
| `fred_cpiaucsl` | `CPIAUCSL` (`units=pc1`) | 957 | 1947-01 → 2026-09 | % YoY | monthly |

Counts and date ranges above were read back from `data/otra.duckdb` after the
2026-11-03 run (`select series_id, count(*), min(period_end), max(period_end)
… where source_id = 'fred'`), not transcribed from the run log.

`pc1` is FRED's documented percent-change-from-a-year-ago transformation, so
`us.cpi_yoy` is a provider-computed figure carrying FRED's provenance rather
than a locally derived number presented as an observation.

The store now holds **88,925 observations across 60 series** (2,376 annual,
3,103 monthly and 83,446 daily rows), and `backend/snapshots/snapshot.json`
carries **60 series / 8,360 month-end points** (month-end aligned; genuine gaps
dropped, never zero-filled; every point settled and never revised, so all 8,360
read `observed`).

## Analytics after the new series

| Signal | Status | Value | Unit | Observed |
|---|---|---|---|---|
| `restrictive-rates` | Inactive | 0.03 | pp | 2026-09-30 |
| `disinflation` | Active | 2.00 | % YoY | 2025-12-31 |
| `labour-softening` | Active | 4.20 | % | 2026-09-30 |
| `inflation-persistence` | Active | 3.88 | % YoY | 2025-12-31 |
| `external-deficit` | Active | −3.83 | % GDP | 2025-12-31 |
| `credit-expansion` | Unavailable | — | % YoY | — |
| `housing-contraction` | Unavailable | — | % YoY | — |
| `liquidity-expansion` | Unavailable | — | % YoY | — |

`restrictive-rates` moved from a stale `1.38 pp @ 2024-12-31` to a current
reading because both legs are now monthly series with identical period ends:
FEDFUNDS 3.75 % minus CPI 3.72 % at 2026-09-30. The new value is *lower*, which
is the honest result — a daily policy rate paired with annual inflation had
been reporting a 2024 relationship as if it were current.

Still unavailable, deliberately: `credit-expansion` (the ingested credit series
is a level in % of GDP, not a growth rate), `housing-contraction` (the BIS
residential property price source was verified reachable on 2026-11-03 but is
not integrated, so there is still no published house-price series) and
`liquidity-expansion` (it requires **China** M2; US M2 is not a substitute). A
present API key did not force any of them to appear.

## Defects found by live data (and fixed)

| Defect | Symptom | Fix |
|---|---|---|
| CLI injected `Settings.model_dump()` (lower-case keys) while jobs declared `auth_env_var="FRED_API_KEY"` | All FRED jobs failed with `missing API key` although the key was configured | Case-insensitive lookup in `Pipeline._lookup_env`, with a regression test |
| `period_bounds()` built `date(year, 13, 1)` for a December observation | `fred_m2sl` failed with `month must be in 1..12, not 13` | `_month_end()` helper that wraps December (monthly and quarterly), tested |
| `GOLDAMGBD228NLBM` discontinued by FRED | Job failed with HTTP 400 `The series does not exist` | Job removed; `mkt.gold` marked `unavailable` with the reason recorded; page keeps its illustrative label |
| Real-rate reading dated by the newest *policy* print | `restrictive-rates` claimed `observedAt: 2026-10-29` while its inflation leg ended in 2024 | Aligned `(period, value)` pairs, then monthly legs (FEDFUNDS + CPI) so the reading dates itself at the last matched month |
| `MacroRelationships` paired two series **by array index** | Build crashed with `Cannot read properties of undefined (reading 'date')` once CPI and policy histories had different lengths | Pairing is now by calendar month with a real month-lag shift; unpaired months are skipped, and "Matched observations" is a true count |
| One provider outage blocked the whole publication | A 502 from World Bank aborted the publish, so no dataset refreshed | `run` now publishes the healthy datasets, keeps each failed series' last valid observations, and still exits `1`; it publishes nothing only when every job failed |
| Economy/market islands serialised whole datasets into inline props | `/economies/united-states` was 3.93 MB of HTML | Components import the data modules themselves and receive ids; pages dropped from megabytes to tens of kilobytes (see below) |

## Frontend payload (measured, `wc -c` on `dist/`)

| Page | Before | After |
|---|---|---|
| `/economies/united-states` | 3,934,990 | 47,434 |
| `/economies` | 3,455,224 | 39,275 |
| `/` (home) | 1,485,171 | 53,491 |
| `/markets` | 456,633 | 48,821 |
| `/markets/wti-crude` | 419,109 | 38,377 |
| whole `dist/` | 33 MB | 6.9 MB |

The largest page is now `/world` at 97 KB. Shared data lives once in a cacheable
JS chunk instead of being repeated per island and per page.

## Consequences visible in the product

- **Markets** `/markets/wti-crude` and `/markets/dxy` read published
  observations. `/markets/gold` still renders
  `Illustrative reference data · not live`; the five equity indices remain
  explicitly illustrative.
- **Economies** `/economies/united-states` reports
  `Published observations · world_bank, fred, bls · latest 2026-10-31`; the
  inflation dimension is now the monthly FRED CPI year-over-year series and the
  policy dimension the effective funds rate.
- **Sources** the provenance table is generated from the snapshot's freshness
  block (60 series with provider, native frequency, latest period, unit and
  observation count), and the FRED catalogue entry now describes what is
  actually ingested instead of claiming it is not.
- **Freshness** every series carries native frequency, latest period,
  observation count and provider; unavailable series say so instead of showing a
  zero.

## Publication integrity

- Month-end alignment withholds an unfinished calendar month; no future-dated
  point is published (latest `us.policy_rate` point is 2026-10-31, the run date;
  all month-end series stop at 2026-09-30).
- `manifest.json` SHA-256 is written last; `npm run data:sync` re-verifies it
  before copying into `src/data/generated/snapshot.json`.
- Atomic writes: a crash mid-publication cannot leave a manifest claiming files
  that were not fully written.
- A partial refresh publishes only stored observations — the failed series keep
  their previous points and their old `retrievedAt`, so freshness stays honest.

## GitHub Actions

Both workflows were written and reviewed locally; neither has run on GitHub.

`.github/workflows/refresh.yml` (pre-existing, reviewed and edited):

- `FRED_API_KEY` is read from `${{ secrets.FRED_API_KEY }}` and scoped to the
  ingestion step only; it is not present in the verify, build or artifact steps.
- Exit `1` (partial) now continues to verify and build with a workflow warning;
  exit `2` (usage), `3` (lock) and `4` (disk preflight) stay fatal.
- `workflow_dispatch` is present, the snapshot-verification step still gates the
  build, and a scan rejects credential-like patterns in `dist/`.
- `permissions: contents: read`, `concurrency` does not cancel an in-progress
  refresh.

`.github/workflows/ci.yml` (new) — push/PR gate with three independent jobs:
`secret-scan` (`node scripts/secret-scan.mjs`), `frontend`
(lint → typecheck → test → build → `npm audit --audit-level=high`) and
`backend` (`pip install -e ".[dev]"` → `pytest` → `python -m otra.cli verify` →
`python -m otra.cli doctor` → `pip-audit`). `permissions: contents: read`,
concurrency cancels superseded runs, only the three official actions are used,
and it never runs the pipeline or touches a secret. `backend/data/` is not
tracked, so `doctor` was checked against that case: a missing store reports
`no store yet; it will be created` rather than failing.

`.github/dependabot.yml` (new) — weekly updates for `github-actions`, `npm` and
`pip`, capped at 5 open PRs.

Every command in both workflows was executed locally (including
`python -m pytest backend/tests -q` from the repository root, exactly as
`refresh.yml` runs it) and both YAML files parse. **The workflows themselves
have not been executed on GitHub** — see “Not verified”.

## Not verified

- The workflow has not run on GitHub, and nothing has been pushed or deployed.
- Response headers (CSP, `X-Frame-Options`) were not observed on a live host;
  only the in-document CSP is verifiable from the static build.
- Hydration is now verified **in a real browser**, not only by a successful
  build and a clean typecheck. Four dependency-free CDP harnesses were run
  against the built site (`npm run preview`): the route sweep (30 routes at six
  widths), the responsive gate (1024/1023/900/375), the interaction suite, and
  `tests/hydration-check.mjs`, which asserts that every rendered signal reading
  equals the published value (4.20 % US unemployment, 2.00 % YoY Eurozone
  HICP, 3.88 % YoY UK inflation, −3.83 % GDP US external deficit, 0.03 pp real
  policy rate), that the three unsourced conditions render as `Unavailable`
  with their explanatory note, and that the crisis replay carries its
  illustrative labels. Playwright is still not a dependency — it is optional
  tooling, not a missing check.
- No release vintages (ALFRED) exist, so `availableAt` is a conservative period
  end rather than a true point-in-time release date.
- FRED responses were verified for the six ingested series only, not for every
  identifier mentioned in the registry.
