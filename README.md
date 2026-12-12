# OTRA — Global Financial Intelligence

A financial research workstation built with Astro, Svelte, TypeScript and
Highcharts, backed by a Python data pipeline that ingests real public economic
and market data and publishes a checksummed snapshot the static site reads at
build time.

Design: editorial grid, warm paper surfaces, burgundy and ink accents, serif
headlines, dense numerics. The design is intentionally unchanged.

## Run locally

Requires Node.js 22+.

```sh
npm ci
npm run dev
```

`npm run dev` starts **both** services and stops them together:

- the AI runtime on `http://127.0.0.1:8787` (using `backend/.venv` and `backend/.env`),
- the site on `http://localhost:4173`.

It reports `AI runtime ready` only when at least one routed provider can answer,
skips a service that is already running, and writes backend output to
`backend/logs/dev-ai.log`. Use `npm run dev:web` for the frontend alone,
`npm run dev:ai` for the runtime alone, and `npm run ai:status` (add `-- --probe`)
for masked diagnostics.

`npm run build` produces `dist/`; `npm run preview` serves it.

### Data

Two kinds of numbers appear in the product, and they are labelled differently:

- **Sourced observations** — ingested from official providers, published in
  `backend/snapshots/snapshot.json`, copied into the build by
  `npm run data:sync` (run automatically before `build`).
- **Illustrative reference data** — deterministic series for anything without a
  verified source. Every point carries `status: 'illustrative'` and
  `sourceId: 'otra-reference'`; the UI and the Sources page say so.

No chart silently substitutes one for the other. A metric with no observation is
shown as unavailable, never as zero and never as a plausible random value.

To refresh data:

```sh
cd backend
python -m venv .venv
pip install -e ".[dev]"
otra-pipeline run        # live fetch + publish (see backend/README.md)
cd ..
npm run data:sync        # verifies the SHA-256 manifest, then copies
npm run build
```

Optional keys (all free) unlock more sources: see `backend/.env.example`.
The site builds and runs with none of them.

### OTRA Times newsroom

The current edition is built from permitted RSS/Atom feeds, not hand-edited
article arrays. `otra-news refresh` fetches, validates, clusters, ranks, finds
Wikimedia Commons photographs and publishes an immutable edition; nothing is
published when validation fails. The static site bakes the latest edition, and
`npm run data:sync` verifies its checksum before copying it.

```sh
cd backend
PYTHONPATH=src python -m otra_news refresh     # fetch and publish a new edition
PYTHONPATH=src python -m otra_news status      # last attempt + last good edition
PYTHONPATH=src python -m otra_news serve       # live JSON on 127.0.0.1:8788
PYTHONPATH=src python -m otra_news daemon --interval 900   # 15-minute loop
```

The open front page revalidates `/times/live.json` on load and every five
minutes and reports the real result; a static host still needs a rebuild to
publish a newer edition. Details and the exact deployment requirement are in
`docs/TIMES_LIVE_EDITION.md`.

### AI runtime (optional)

Explain This, narration and the Ask OTRA panel on `/research` are served by a
local AI service that reads the same published snapshot:

`npm run dev` already starts it. To run it on its own:

```sh
npm run dev:ai     # or: cd backend && PYTHONPATH=src python -m otra_ai
npm run ai:probe   # which configured models answer, live
```

It starts with **zero credentials**. In that state Explain This falls back to
its authored reference explanation, narration falls back to the browser voice,
and chat says the service is running but no provider key is configured — it
never fabricates an answer. `/readyz` reports `503 degraded` until at least one
provider is configured.

To activate NVIDIA NIM, put one rotated key in the ignored `backend/.env`:

```sh
# One rotated key serves every NVIDIA model slot.
NVIDIA_API_KEY=<your-rotated-key>
```

The five model ids and the sequential fallback chain are in
`backend/.env.example`; chains, budgets and TTS settings are server-side. The
frontend only needs `PUBLIC_AI_API_URL` (see the root `.env.example`).
Details: `docs/AI_ARCHITECTURE.md`.

## Product surfaces

- Observatory with market, macro, signal and historical context.
- Ten market dossiers; four are sourced (Bitcoin, WTI crude, the broad dollar
  index and the US 10-year Treasury) and the five equity indices remain
  explicitly illustrative — S&P 500 and NASDAQ Composite have a verified FRED
  source that is not yet integrated, the other three have no verified source.
- Six economy dossiers with ten-dimensional Country DNA. Growth, inflation and
  unemployment are sourced for the US, UK, Japan, China and India (annual World
  Bank; monthly for US unemployment and Eurozone inflation); everything else is
  labelled illustrative.
- Chronoscape with geography, event filters, timeline and causal transmission.
- Thirteen historical dossiers and six interactive crisis replays (curated
  prose; replay paths are declared reconstructions).
- OTRA Times: an automatically refreshed current edition built from named feeds, a year-by-year retrospective archive from 1900, and permanent per-edition permalinks.
- Five comparison modes, eight signal conditions with detail pages. Signals are
  computed from real observations where their inputs are sourced.
- Six Labs, including a Yield Curve Lab that now shows the observed US Treasury
  curve (and 10Y–2Y / 10Y–3M spreads) alongside its constructed reference curve.
- Snapshot-grounded Explain This (Student / Teacher / Professional), optional
  narration with browser fallback, and an Ask OTRA research chat that cannot
  browse or invent prices.
- Structured research reports, global search, shared Time Machine date context,
  a Sources page listing observation-level provenance and freshness, and a
  responsive product index at `/showcase`.

## Data contract

- Timestamps and dates: `availableAt` is when a value became knowable, `date` is
  the period anchor. There are **no release vintages**, so the Time Machine's
  "Visible Then" view cannot claim point-in-time truth; the interface discloses
  this.
- Frequencies: providers publish daily, monthly, quarterly and annual data.
  Each series publishes its own cadence in `frequency` (the current
  publication is 35 annual, 20 daily, 5 monthly) and its month-end grid in
  `alignment`, so an annual figure is never presented as if it moved monthly.
  Nothing is interpolated mid-period.
- Missing values are omitted, never interpolated or zero-filled.
- Calculations live in `src/calculations/` and mirror the Python implementations
  in `backend/src/otra/analytics.py`; correlation and similarity are descriptive,
  never causal or predictive claims.

## Engineering

```sh
npm run typecheck
npm run lint
npm test
npm run build
```

The site is statically rendered; Svelte hydrates interactive islands and
Highcharts loads only where used. Fonts and geography are bundled locally.

Security: Astro generates a Content-Security-Policy meta tag per page with
`script-src 'self'` plus SHA-256 hashes for its inline hydration scripts, and
`public/_headers` provides HSTS, `X-Content-Type-Options`, `X-Frame-Options`,
`Referrer-Policy` and `Permissions-Policy` for hosts that support it. The host
must not add a second CSP header (it cannot carry the per-build hashes). See
`SECURITY.md` — including the limitation that `.openai/hosting.json` does not
itself apply response headers.

## Deployment

The project is configured as a static site (`.openai/hosting.json` publishes
`dist/`). Any static host can serve the output; configure its not-found handling
to use `404.html` and apply the headers from `public/_headers` at the host or
reverse proxy.

A scheduled refresh (`.github/workflows/refresh.yml`) runs pipeline → verify →
build daily and uploads `dist/`. It does not deploy: publication requires
hosting credentials that are not in the repository.

## Documentation

- `backend/README.md` — setup, architecture, schema, analytics, refresh,
  troubleshooting, data limitations.
- `docs/ARCHITECTURE.md` — how a provider row becomes a rendered number.
- `docs/DEPLOYMENT.md` — deployment runbook, header policy, backup/restore,
  and the list of checks that are **not** verified until a real host exists.
- `SECURITY.md` — threat model, controls, incident response, verified checks.
- `VALIDATION.md` — the gates that actually pass.
- `docs/implementation/SERIES_COVERAGE.md` — every series, wired and unwired,
  with the source research behind each gap.
- `docs/implementation/OWNER_ACTION_CHECKLIST.md` — the short list of things
  only the repository owner can do.
- `docs/implementation/REMAINING_WORK_LOG.md` — what was done, in order, with
  the phase log.
- `BACKEND_00_REPOSITORY_AUDIT.md`, `BACKEND_01_DATA_SOURCE_BLUEPRINT.md` —
  repository audit and per-metric source mapping.
