# Verification record

Every result below was produced by running the command in this working tree.
Every number is copied from command output; nothing is inferred from the
existence of a file.

- 2026-10-30 — keyless pipeline, snapshot publication, frontend integration.
- 2026-10-31 (a) — FRED activation with a locally configured key, plus the
  fixes that live data exposed.
- 2026-10-31 (b) — monthly CPI and monthly fed funds series, partial-refresh
  publication, and the payload/alignment defects the new data exposed.

## Gates (2026-10-31, latest run)

| Gate | Command | Result |
|---|---|---|
| Backend tests | `pytest -o addopts="" -q` (in `backend/`) | **407 passed**, exit 0 |
| Frontend tests | `npm test` | **59 passed**, 0 failed |
| Type checking | `npm run typecheck` | 0 errors, 0 warnings |
| Linting | `npm run lint` | clean, exit 0 |
| Production build | `npm run build` | **107 pages**, exit 0 |
| Full pipeline (live, with key) | `otra-pipeline --log-level INFO run` | **47 jobs, 55,938 observations, 0 failures**, exit 0, snapshot published (58 series) |
| Data sync | `npm run data:sync` | manifest verified (`sha256 729197006eb0…`), 58 series copied |
| Snapshot integrity | `otra-pipeline verify` | `snapshot verified` |
| Python audit | `pip-audit` | `No known vulnerabilities found` |
| Node audit | `npm audit --omit=dev` | 3 low (build-time `deepmerge` via `@sveltejs/vite-plugin-svelte`), accepted |
| Key material outside `.env` | grep for the 32-char key across the tree | only `backend/.env` (ignored); not in the snapshot, `src/data/generated/`, `dist/` or logs |
| `.env` handling | `git check-ignore -v backend/.env` | ignored by `.gitignore:2`; no `.env` tracked |
| Whitespace | `git diff --check` | clean, exit 0 |

The key is read through the project's settings loader (`backend/.env`) and is
redacted in logs as `api_key=%5BREDACTED%5D`. It was never passed on a command
line or written to any tracked file.

## FRED ingestion actually executed

Six FRED jobs ran against the live API in the full pipeline run above.

| Job | FRED id | Observed | Coverage | Unit | Native frequency |
|---|---|---|---|---|---|
| `fred_dff` | `DFF` | 26,419 | 1954-07-01 → 2026-10-29 | % | daily |
| `fred_dcoilwtico` | `DCOILWTICO` | 10,649 | 1986-01-02 → 2026-10-27 | USD/bbl | daily |
| `fred_dtwexbgs` | `DTWEXBGS` | 5,430 | 2006-01-02 → 2026-10-23 | index | daily |
| `fred_m2sl` | `M2SL` | 813 | 1959-01 → 2026-09 | USD billions | monthly |
| `fred_fedfunds` | `FEDFUNDS` | 867 | 1954-07 → 2026-09 | % | monthly |
| `fred_cpiaucsl` | `CPIAUCSL` (`units=pc1`) | 957 | 1947-01 → 2026-09 | % YoY | monthly |

`pc1` is FRED's documented percent-change-from-a-year-ago transformation, so
`us.cpi_yoy` is a provider-computed figure carrying FRED's provenance rather
than a locally derived number presented as an observation.

The store now holds **55,938 observations across 58 series**, and
`backend/snapshots/snapshot.json` carries **58 series / 4,842 monthly points**
(month-end aligned; genuine gaps dropped, never zero-filled).

## Analytics after the new series

| Signal | Status | Value | Unit | Observed |
|---|---|---|---|---|
| `restrictive-rates` | Inactive | 0.03 | pp | 2026-09-30 |
| `disinflation` | Watch | 2.80 | % YoY | 2025-12-31 |
| `labour-softening` | Active | 4.50 | % | 2026-09-30 |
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
is a level in % of GDP, not a growth rate), `housing-contraction` (no
house-price series) and `liquidity-expansion` (it requires **China** M2; US M2
is not a substitute). A present API key did not force any of them to appear.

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
  block (58 series with provider, native frequency, latest period, unit and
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

`.github/workflows/refresh.yml` was reviewed and edited locally:

- `FRED_API_KEY` is read from `${{ secrets.FRED_API_KEY }}` and scoped to the
  ingestion step only; it is not present in the verify, build or artifact steps.
- Exit `1` (partial) now continues to verify and build with a workflow warning;
  exit `2`/`3` stays fatal.
- `workflow_dispatch` is present, the snapshot-verification step still gates the
  build, and a scan rejects credential-like patterns in `dist/`.
- The YAML parses. **It has not been executed on GitHub** — see “Not verified”.

## Not verified

- The workflow has not run on GitHub, and nothing has been pushed or deployed.
- Response headers (CSP, `X-Frame-Options`) were not observed on a live host;
  only the in-document CSP is verifiable from the static build.
- Hydration was verified by a successful build and a clean typecheck, not by
  driving a browser; the islands' props changed shape, so a click-through of
  chart selectors is the remaining manual check.
- No release vintages (ALFRED) exist, so `availableAt` is a conservative period
  end rather than a true point-in-time release date.
- FRED responses were verified for the six ingested series only, not for every
  identifier mentioned in the registry.
