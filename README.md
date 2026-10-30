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

The development server uses port 4173. `npm run build` produces `dist/`;
`npm run preview` serves it.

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

## Product surfaces

- Observatory with market, macro, signal and historical context.
- Ten market dossiers; two are now sourced (Bitcoin, US 10-year Treasury) and
  five equity indices remain explicitly illustrative pending a verified source.
- Six economy dossiers with ten-dimensional Country DNA. Growth, inflation and
  unemployment are sourced for the US, UK, Japan, China and India (annual World
  Bank; monthly for US unemployment and Eurozone inflation); everything else is
  labelled illustrative.
- Chronoscape with geography, event filters, timeline and causal transmission.
- Thirteen historical dossiers and six interactive crisis replays (curated
  prose; replay paths are declared reconstructions).
- OTRA Times: five editions, fifteen authored articles.
- Five comparison modes, eight signal conditions with detail pages. Signals are
  computed from real observations where their inputs are sourced.
- Six Labs, including a Yield Curve Lab that now shows the observed US Treasury
  curve (and 10Y–2Y / 10Y–3M spreads) alongside its constructed reference curve.
- Structured research reports, global search, shared Time Machine date context,
  a Sources page listing observation-level provenance and freshness, and a
  responsive product index at `/showcase`.

## Data contract

- Timestamps and dates: `availableAt` is when a value became knowable, `date` is
  the period anchor. There are **no release vintages**, so the Time Machine's
  "Visible Then" view cannot claim point-in-time truth; the interface discloses
  this.
- Frequencies: providers publish daily, monthly, quarterly and annual data.
  Series are aligned to month-ends for the frozen frontend contract, and the
  provider's own cadence is preserved in `nativeFrequency` — never hidden.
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
- `SECURITY.md` — threat model, controls, incident response, verified checks.
- `BACKEND_00_REPOSITORY_AUDIT.md`, `BACKEND_01_DATA_SOURCE_BLUEPRINT.md` —
  repository audit and per-metric source mapping.
- `VALIDATION.md` — the gates that actually pass.
