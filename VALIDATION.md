# Verification record

All results below were produced by running the command in this working tree.
Every number is copied from command output; nothing is inferred from the
existence of a file.

- 2026-10-30 — keyless pipeline, snapshot publication, frontend integration.
- 2026-10-31 — FRED activation with a locally configured key, plus the fixes
  that live data exposed.

## Gates (2026-10-31, after the FRED activation)

| Gate | Command | Result |
|---|---|---|
| Backend tests | `pytest -o addopts="" -q` (in `backend/`) | **403 passed**, exit 0 |
| Frontend tests | `npm test` | **59 passed**, 0 failed |
| Type checking | `npm run typecheck` | 0 errors, 0 warnings |
| Linting | `npm run lint` | clean, exit 0 |
| Production build | `npm run build` | **107 pages**, exit 0 |
| Full pipeline (live, with key) | `otra-pipeline --log-level INFO run` | **45 jobs, 54,114 observations, 0 failures**, exit 0, snapshot published (56 series) |
| Data sync | `npm run data:sync` | manifest verified (`sha256 42388fb397e4…`), 56 series copied |
| Snapshot integrity | `otra-pipeline verify` | `snapshot verified` |
| Python audit | `pip-audit` | no known vulnerabilities (local package not on PyPI, skipped) |
| Node audit | `npm audit --omit=dev` | 3 low (build-time `deepmerge`), accepted |
| Secrets in snapshot / `src/data/generated` / `dist` / logs | key and `api_key=` pattern scan | none found |
| `.env` handling | `git check-ignore -v backend/.env` | ignored by `.gitignore:2`; no `.env` tracked |
| Whitespace | `git diff --check` | clean |

`npm audit` reports three low advisories in a build-time dependency
(`deepmerge` via `@sveltejs/vite-plugin-svelte`); they are not in the runtime
bundle. No high or critical advisory is present.

## FRED ingestion actually executed

`otra-pipeline --log-level INFO ingest --only fred_dff fred_dcoilwtico fred_dtwexbgs fred_m2sl`
against the live API with the key read from `backend/.env`:

| Job | FRED id | Observed | Coverage | Unit | Native frequency |
|---|---|---|---|---|---|
| `fred_dff` | `DFF` | 26,419 | 1954-07-01 → 2026-10-29 | % | daily |
| `fred_dcoilwtico` | `DCOILWTICO` | 10,649 | 1986-01-02 → 2026-10-27 | USD/bbl | daily |
| `fred_dtwexbgs` | `DTWEXBGS` | 5,430 | 2006-01-02 → 2026-10-23 | index | daily |
| `fred_m2sl` | `M2SL` | 813 | 1959-01 → 2026-09 | USD billions | monthly |

Run summary: **4/4 jobs ok, 43,311 observations, 0 failures, exit 0**. The key
was never printed: request URLs in logs and errors show `api_key=%5BREDACTED%5D`.

After publication the store holds **54,115 observations across 56 series**, of
which **1,393 are genuine missing values** (stored as `NULL`, never zero), and
`backend/snapshots/snapshot.json` carries **56 series / 3,031 monthly points**.

## Defects found by live data (and fixed)

| Defect | Symptom | Fix |
|---|---|---|
| CLI injected `Settings.model_dump()` (lower-case keys) into the pipeline, which looked up `auth_env_var="FRED_API_KEY"` | All five FRED jobs failed with `missing API key` although the key was configured | Case-insensitive env lookup in `Pipeline._lookup_env`, plus a regression test |
| `period_bounds()` built `date(year, 13, 1)` for a December monthly/quarterly observation | `fred_m2sl` failed with `month must be in 1..12, not 13` | `_month_end()` helper that wraps December; verified for monthly and quarterly |
| `GOLDAMGBD228NLBM` removed from FRED | Job failed with HTTP 400 `The series does not exist` | Job removed from the catalogue; `mkt.gold` marked `unavailable`; reason recorded in `metrics.json` and `data_sources.json` |
| A real-rate reading was dated by the newest *policy* print | `restrictive-rates` claimed `observedAt: 2026-10-29` while its inflation leg ended in 2024 | `real_rate_series()` returns aligned `(period, value)` pairs; the signal is dated by the last matched period (now `2024-12-31`) |

## Consequences visible in the product

- **Markets** `/markets/wti-crude` and `/markets/dxy` now read published
  observations (`Published observations · fred · latest 2026-10-31 · USD/bbl`
  and `· index`). `/markets/gold` still renders
  `Illustrative reference data · not live` — no permitted gold source exists.
  The five equity indices remain explicitly illustrative.
- **Economies** `/economies/united-states` reports
  `Published observations · world_bank, fred, bls · latest 2026-10-31 · other
  series illustrative`; the policy dimension is now the FRED effective funds
  rate instead of a reference series.
- **Signals** recomputed from stored observations:
  `restrictive-rates` Active 1.38 pp (2024-12-31), `disinflation` Watch 2.8 %
  (2025-12-31), `labour-softening` Active 4.5 % (2026-09-30),
  `inflation-persistence` Active 3.88 % (2025-12-31), `external-deficit` Active
  −3.83 % GDP (2025-12-31). `credit-expansion` stays Unavailable (credit is a
  level, not a growth rate), `housing-contraction` stays Unavailable (no
  house-price series) and `liquidity-expansion` stays Unavailable because it
  requires **China** M2, which is not sourced — US M2 does not substitute for it.
- **Freshness** metadata lists native frequency, latest period, observation
  count and provider for every series.

## Publication integrity

- Month-end alignment still withholds an unfinished calendar month;
  **0 future-dated points** in the published snapshot when checked against the
  run date (2026-10-31).
- `manifest.json` SHA-256 written last; `npm run data:sync` re-verified it
  before copying into `src/data/generated/snapshot.json`.
- No credential appears in the snapshot, the generated frontend data, `dist/`
  or `backend/logs/`.

## Transient provider behaviour observed

During a full keyless run, `api.worldbank.org` returned HTTP 502 for four
indicator requests, each retried four times with backoff before failing. The run
then reported a partial failure and **did not publish**, leaving the previous
verified snapshot in place — the intended fail-safe. FRED, Treasury, ECB,
Eurostat, BLS and CoinGecko answered normally. A single provider outage can
therefore block a scheduled publish; retrying the workflow is the current
remedy.

## Not verified

- The GitHub Actions workflow was parsed and its commands checked locally, but
  it has not been executed on GitHub (nothing was pushed).
- Deployment was not performed; no hosting credentials were used.
- Response headers were not observed on a live host; only the in-document CSP is
  verifiable from the static build. `frame-ancestors` is ignored in a meta CSP,
  so `X-Frame-Options` depends on the host.
- No release vintages (ALFRED) exist, so `availableAt` is not a point-in-time
  release date and "Visible Then" remains a disclosure-bounded approximation.
- Live FRED responses were verified only through the pipeline above, not for
  every FRED series identifier in the registry.
