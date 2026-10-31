# OTRA backend

Data pipeline, canonical storage, deterministic analytics and snapshot
publication for the OTRA frontend. The frontend is a static Astro build; this
backend produces the JSON snapshot it reads at build time.

```
providers ──▶ adapters ──▶ validation ──▶ DuckDB ──▶ analytics ──▶ snapshot.json + manifest
                                                                        │
                                                        npm run data:sync (checksum-checked)
                                                                        ▼
                                                            Astro build ──▶ dist/
```

## Requirements and setup

- Python **3.11+** (verified on 3.14 in this environment)
- Node **22+** for the frontend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    POSIX: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env      # optional: every value may stay empty
```

Nothing in this file requires a paid service. Every key is optional; without
keys the pipeline still refreshes all keyless sources.

## Commands

```bash
otra-pipeline list-jobs          # every job that would run (no network)
otra-pipeline ingest             # fetch + parse + store, no publication
otra-pipeline ingest --only bls_unemployment
otra-pipeline publish            # build snapshot from stored data (offline)
otra-pipeline run                # ingest + publish under a non-blocking file lock
otra-pipeline verify             # re-hash the published snapshot
pytest                           # 407 tests, no credentials required
```

Global flag comes **before** the subcommand: `otra-pipeline --log-level DEBUG run`.

Exit codes: `0` success, `1` partial failure or failed verification, `2`
usage/configuration error, `3` another run holds the lock (scheduler should
skip, not queue).

`run` publishes even when some jobs fail: each failed series keeps its last
valid observations, so a single provider outage no longer freezes every healthy
dataset. It publishes nothing only when *every* job failed (there is no new
data, and rewriting the snapshot would imply otherwise), and it still exits `1`
so a scheduler sees the partial result.

## Configuration

All variables are read from the environment or `backend/.env`. No default is a
usable credential. See `.env.example` for the annotated list.

| Variable | Effect when empty |
|---|---|
| `FRED_API_KEY` | FRED jobs are omitted entirely; WTI, broad dollar, US policy rate and US M2 stay unavailable and their pages keep the illustrative label |
| `BEA_API_KEY` | No BEA adapter exists yet; reserved |
| `BLS_API_KEY` | BLS still works at the lower public quota |
| `COINGECKO_API_KEY` | CoinGecko still works at the public rate limit |
| `LLM_API_KEY` + `LLM_BASE_URL` + `LLM_MODEL` | No AI layer exists in this implementation; reserved |
| `OTRA_ADMIN_TOKEN` | Admin operations are disabled (none are exposed) |
| `OTRA_DATA_DIR`, `OTRA_SNAPSHOT_DIR`, `OTRA_RAW_DIR`, `OTRA_LOG_DIR` | Defaults under `backend/` |

`ALLOW_INSECURE_URLS` must stay `false`; only tests set it.

### FRED-backed series (activated 2026-10-31)

With `FRED_API_KEY` present the pipeline ingests these six jobs. Native
frequency and units come from FRED's series metadata; nothing is resampled at
ingestion (month-end alignment happens only in the published snapshot). The key
is read from `backend/.env` / the environment, never placed in a URL argument of
a shell command, and redacted from every log line.

| OTRA series | FRED id | Unit | Native frequency | Coverage ingested |
|---|---|---|---|---|
| `us.policy_rate` | `DFF` | % | daily | 1954-07-01 → 2026-10-29 (26,419) |
| `mkt.wti` | `DCOILWTICO` | USD/bbl | daily | 1986-01-02 → 2026-10-27 (10,649) |
| `mkt.dxy` | `DTWEXBGS` | index | daily | 2006-01-02 → 2026-10-23 (5,430) |
| `us.m2_level` | `M2SL` | USD billions | monthly | 1959-01 → 2026-09 (813) |
| `us.policy_rate_monthly` | `FEDFUNDS` | % | monthly | 1954-07 → 2026-09 (867) |
| `us.cpi_yoy` | `CPIAUCSL` (`units=pc1`) | % YoY | monthly | 1947-01 → 2026-09 (957) |

The last two exist for the real-rate signal: a daily policy rate can only align
with a monthly price index by a coincidental date match, so both legs are
monthly and share the same period end. `pc1` is FRED's own documented
percent-change-from-a-year-ago transformation, so `us.cpi_yoy` keeps FRED's
provenance instead of being a locally derived number presented as an
observation. The US inflation dimension on `/economies/united-states` now reads
this monthly series; the annual World Bank figure is still published.

`DTWEXBGS` is the Federal Reserve's *broad* dollar index, not the ICE DXY
futures contract; the UI says so. `mkt.gold` is intentionally not a FRED job
(see the limitations table).

## Modules

| Module | Responsibility |
|---|---|
| `config.py` | Environment settings, fail-fast validation, no secret defaults |
| `http.py` | Single hardened outbound client: TLS verified, SSRF-guarded, size-capped, bounded retries, credential-redacted errors |
| `observations.py` | Canonical `Observation` schema, provenance invariants, collection validation |
| `store.py` | DuckDB persistence with parameterised upserts (idempotent re-ingest) |
| `raw.py` | Verbatim raw captures with SHA-256 and retrieval metadata |
| `adapters/` | One parser per provider (`world_bank`, `treasury`, `bls`, `ecb`, `eurostat`, `coingecko`, `fred`) |
| `jobs.py` / `catalog.py` | Declarative job catalogue; keyed jobs appear only when the key exists |
| `pipeline.py` | Fetch → capture → parse → store, one failing job never aborts the rest |
| `derived.py` | Signals, yield curve and freshness computed from stored observations |
| `signals.py` | Signal algorithm mirroring `src/services/signals.ts` exactly |
| `analytics.py` | Deterministic math (returns, drawdowns, volatility, correlation, percentile, similarity) |
| `snapshot.py` | Frontend contract translation, month-end alignment, atomic + checksummed publication |
| `scheduling.py` | Cross-platform non-blocking file lock |
| `security/` | Hashing/manifests, path confinement, URL/SSRF policy, token comparison, sanitisation |
| `logging_setup.py` | JSON logs with secret masking |
| `registry.py` | Loads and cross-validates `config/metrics.json` and `config/data_sources.json` |

## Data model

`Observation` is immutable and carries: `series_id`, `entity`, `indicator`,
`metric`, `period_start`, `period_end`, `value` (**`None` means missing — never
zero**), `unit`, `frequency`, `status` (`final`/`provisional`/`illustrative`),
`validation`, `available_at`, `retrieved_at` (timezone-aware UTC), `source_id`,
`source_series_id`, `provenance_url`, `raw_checksum`, `revision`, `notes`.

Invariants enforced by validators and tests:

- A sourced observation must carry full provenance; an illustrative one must
  carry a disclosure note and can never share a series with sourced data.
- `available_at >= period_end`; timestamps are timezone-aware.
- A series cannot mix units or frequencies, or contain duplicate periods.
- Re-ingesting the same provider response is idempotent (upsert keyed on series
  and period).

Schema versions: observations `1`, snapshots `"1"`. A version mismatch raises;
there is no silent reinterpretation.

## Analytics methodology

Formulas and limits, matching the frontend's `src/calculations/index.ts`:

| Metric | Formula | Notes |
|---|---|---|
| Simple return | `(vₜ/vₜ₋₁ − 1) × 100` | Requires ≥2 observations; a zero baseline is invalid |
| Drawdown | `(v / runningPeak − 1) × 100` | Path-dependent; never positive |
| Rolling volatility | `stdev(returns, w)` | Window needs ≥2 returns; annualisation factor is not applied automatically |
| Pearson correlation | `Σ(x−x̄)(y−ȳ) / √(Σ(x−x̄)²·Σ(y−ȳ)²)` | Returns `None` for <3 points or zero variance; **not causation** |
| Percentile | `100 × count(≤ v) / n` | Ties raise the rank |
| Similarity | `100 × max(0, 1 − standardized RMS distance / 2)` | Descriptive only; never a forecast |
| Signal status | threshold/operator table | `Active` / `Watch` / `Inactive`; `Unavailable` when no observation |
| Signal strength | percentile (flipped for `below`) | Computed, never authored |
| Yield spread | `y(long) − y(short)` in percentage points | Emitted only when both tenors exist on the same date |
| Real rate | policy − inflation, aligned by date | No interpolation; a missing leg drops the observation |

Missing data is never forward-filled, interpolated or zeroed.

## Snapshot contract

`backend/snapshots/snapshot.json` (schema `"1"`):

```jsonc
{
  "schema_version": "1",
  "generated_at": "…",            // UTC, seconds
  "frequency": "monthly",         // frontend's frozen cadence
  "series": [{
    "id": "us.inflation",
    "label": "Inflation, consumer prices (annual %)",
    "unit": "%",
    "frequency": "monthly",       // published cadence
    "nativeFrequency": "annual",  // provider cadence, never hidden
    "status": "available",        // or "unavailable"
    "sourceIds": ["world_bank"],
    "points": [{ "date": "2025-12-31", "value": 2.9, "availableAt": "2025-12-31",
                 "sourceId": "world_bank", "unit": "%", "status": "revised" }]
  }],
  "signals":   [{ "id": "labour-softening", "status": "Active", "value": 4.5,
                  "duration": 2, "percentile": 78.4, "strength": 78.4,
                  "series": ["us.unemployment"], "observedAt": "…",
                  "sources": ["bls"], "available": true, "…": "…" }],
  "yieldCurve": { "asOf": "2026-10-29", "available": true,
                  "tenors": [{ "id": "10y", "label": "10Y", "value": 4.15 }],
                  "spread10y2y": 0.37, "spread10y3m": 0.42,
                  "classification": "Upward sloping", "source": "us_treasury" },
  "freshness": { "available": true, "series": [/* per-series recency, counts */] }
}
```

Rules:

- Observations are resampled onto **calendar month-ends** only because the
  frontend pins monthly; the provider cadence is preserved in
  `nativeFrequency`. An annual figure maps to 31 December of its year. Nothing
  is interpolated mid-period.
- `availableAt` is the later of the source's availability and the month-end
  anchor, so a point never claims to be visible before the date it is labelled.
- A series with no real observations is still emitted with
  `status: "unavailable"` and empty `points`, so the UI shows an empty state
  rather than a flat line at zero.
- `manifest.json` carries a SHA-256 per file and is written last.
  `npm run data:sync` verifies it before copying into
  `src/data/generated/snapshot.json`.

## Refresh, scheduling and publication

A scheduled script alone does not update a static site. The complete path is:

```
otra-pipeline run  →  otra-pipeline verify  →  npm run build  →  publish dist/
```

`.github/workflows/refresh.yml` runs the first three daily at 05:15 UTC (plus
manual dispatch), uploads `dist/` as an artifact, and fails closed if the
snapshot does not verify. A *partial* refresh (exit `1`) still builds and
uploads — the healthy datasets were published — but the job records a warning;
exit `2`/`3` stays fatal. It does **not** deploy: publishing needs hosting
credentials that are not in this repository. To complete the path, add the
deployment step your host requires, using a repository secret.

`npm run build` automatically runs `scripts/sync-snapshot.mjs`, which re-verifies
the manifest checksum and copies the snapshot into the build tree. A tampered
snapshot therefore fails the build instead of being published.

## Testing

```bash
pytest -q                    # 407 tests, fixtures only, no network or keys
pytest tests/test_security.py -q
```

Fixtures under `tests/fixtures/` are captured provider payloads, so adapters are
tested against real response shapes. Tests never require credentials.

## Known data limitations

| Gap | Effect | Status |
|---|---|---|
| No free daily equity-index source verified (S&P 500, Nasdaq 100, NIFTY 50, Nikkei 225, STOXX 600) | These five market dossiers stay illustrative | Documented, never substituted with a proxy |
| No live gold source | `/markets/gold` keeps its illustrative reference series | FRED discontinued the LBMA fixing series (`GOLDAMGBD228NLBM` → 400 "series does not exist", checked 2026-10-31) and LBMA's own JSON rejects programmatic clients (403). A licensed feed is required |
| US inflation also has an annual World Bank series | The dossier and the real-rate signal use the monthly FRED CPI (`us.cpi_yoy`) instead, so `restrictive-rates` is dated to the latest matched month | Both series are published with their own unit and native frequency |
| Eurozone-wide growth/labour/credit not ingested | Eurozone maps inflation only (EA20 HICP); Germany's series is never used as a proxy | Documented |
| Credit is a level (% of GDP), not growth | The "private credit growth" dimension and its signal stay illustrative | Deliberate: never mislabel a level as a growth rate |
| China M2, China/India/Eurozone house prices | `liquidity-expansion`, `housing-contraction` stay `Unavailable` | Documented |
| No vintage data (ALFRED) | `availableAt` is not a true point-in-time release date | Disclosed in UI and methodology |
| BEA and GDELT | Registry entries only; no adapter. BEA needs a UserID and has no consumer; GDELT is news, which the numeric schema does not model | Documented |
| IMF, ONS, Stooq | Unreachable or bot-walled from this environment | Documented |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `missing API key in FRED_API_KEY` | A keyed job ran without a credential (for example an explicit `ingest --only`) | Provide the key, or omit the job; with no key configured they are never queued |
| `another run holds the lock` (exit 3) | A previous run is live | Wait; the OS lock is released automatically if the process died |
| `snapshot failed verification` | File edited after publication or interrupted write | Re-run `otra-pipeline run` from sources |
| `CERTIFICATE_VERIFY_FAILED` on Eurostat | System CA store lacks the EU chain | The client already uses `certifi`; do not disable verification |
| `checksum mismatch` during `npm run build` | Snapshot changed outside the pipeline | Re-run the pipeline, then rebuild |
| Pipeline reports partial failure (exit 1) | One provider failed; others succeeded | Inspect the run summary; healthy sources are still stored and published, and the failed series keep their previous observations |
