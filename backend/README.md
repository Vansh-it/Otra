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
otra-pipeline backup             # verified archive of store + snapshots (never copies .env)
otra-pipeline restore <archive> [--into DIR] [--apply]   # verify, then place without deleting
otra-pipeline doctor             # preflight: disk, log dir, schema, lock, snapshot
pytest                           # 499 tests, no credentials required
```

The suite is 459 pipeline tests plus 40 AI-runtime tests. The AI service is a
separate package in the same `src/` tree and has its own lifecycle:

```bash
PYTHONPATH=src python -m otra_ai              # serves 127.0.0.1:8787; no credentials needed
PYTHONPATH=src python -m otra_ai.probe --live  # verify configured models against the provider
```

With no provider keys it still starts and answers honestly (`ai_unavailable` /
`tts_unavailable`, `/readyz` reports `503 degraded`) instead of fabricating
output. A single `NVIDIA_API_KEY` activates every NVIDIA model slot. See
`docs/AI_ARCHITECTURE.md` and the AI block in `.env.example`.

Global flag comes **before** the subcommand: `otra-pipeline --log-level DEBUG run`.

Exit codes: `0` success, `1` partial failure or failed verification, `2`
usage/configuration error, `3` another run holds the lock (scheduler should
skip, not queue), `4` operational preflight failed (disk below the free-space
floor — checked before any network call, so a run never starts it cannot
finish).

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
| `OTRA_DATA_DIR`, `OTRA_SNAPSHOT_DIR`, `OTRA_RAW_DIR`, `OTRA_LOG_DIR`, `OTRA_BACKUP_DIR` | Defaults under `backend/` |

`ALLOW_INSECURE_URLS` must stay `false`; only tests set it.

Removed in the November 2026 configuration cleanup, because OTRA has no HTTP
service: `OTRA_ADMIN_TOKEN`, `ADMIN_ENABLED`, `RATE_LIMIT_READ_RPM`,
`RATE_LIMIT_ADMIN_RPM` and `CORS_ORIGINS`. The only pacing left is outbound —
`HTTP_HOST_MIN_INTERVAL_SECONDS` spaces requests per provider host.

### FRED-backed series (activated 2026-10-31, re-ingested 2026-11-03)

With `FRED_API_KEY` present the pipeline ingests these six jobs. Native
frequency and units come from FRED's series metadata; nothing is resampled at
ingestion (month-end alignment happens only in the published snapshot). The key
is read from `backend/.env` / the environment, never placed in a URL argument of
a shell command, and redacted from every log line.

| OTRA series | FRED id | Unit | Native frequency | Coverage ingested |
|---|---|---|---|---|
| `us.policy_rate` | `DFF` | % | daily | 1954-07-01 → 2026-10-30 (26,420) |
| `mkt.wti` | `DCOILWTICO` | USD/bbl | daily | 1986-01-02 → 2026-10-27 (10,649) |
| `mkt.dxy` | `DTWEXBGS` | index | daily | 2006-01-02 → 2026-10-30 (5,435) |
| `us.m2_level` | `M2SL` | USD billions | monthly | 1959-01 → 2026-09 (813) |
| `us.policy_rate_monthly` | `FEDFUNDS` | % | monthly | 1954-07 → 2026-10 (868) |
| `us.cpi_yoy` | `CPIAUCSL` (`units=pc1`) | % YoY | monthly | 1947-01 → 2026-09 (957) |

Counts and ranges are read back from `data/otra.duckdb`
(`select series_id, count(*), min(period_end), max(period_end) … where
source_id = 'fred'`), not transcribed from the run log.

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

`backend/snapshots/snapshot.json` (schema `"1"`). Every field below was read
back from the published file, not from the builder:

```jsonc
{
  "schema_version": "1",
  "generated_at": "2026-11-03T09:06:09+00:00",  // UTC, seconds
  "frequency": "monthly",     // documented alias of `alignment`
  "alignment": "monthly",     // every point sits on a calendar month-end
  "series": [{
    "id": "us.inflation",
    "label": "Inflation, consumer prices (annual %)",
    "unit": "%",
    "frequency": "annual",       // provider cadence — what the UI shows
    "nativeFrequency": "annual", // the same value, kept for older readers
    "alignment": "monthly",      // where its points sit on the grid
    "status": "available",       // or "unavailable"
    "sourceIds": ["world_bank"],
    "points": [{ "date": "2024-12-31", "value": 2.94952520485207,
                 "availableAt": "2024-12-31", "sourceId": "world_bank",
                 "unit": "%", "status": "observed", "revision": 0 }]
  }],
  "signals": [{ "id": "labour-softening", "name": "…", "status": "Active",
                "value": 4.2, "unit": "%", "direction": "Rising",
                "operator": "…", "threshold": …, "duration": 2,
                "percentile": …, "strength": …, "observedAt": "2026-09-30",
                "series": ["us.unemployment"], "sources": ["bls"],
                "economy": "…", "indicator": "…", "caveat": "…",
                "available": true }],
  "yieldCurve": { "asOf": "2026-11-02", "available": true,
                  "tenors": [{ "id": "10y", "label": "10Y", "value": 4.15 }],
                  "spread10y2y": 0.37, "spread10y3m": 0.42,
                  "classification": "Upward sloping", "source": "us_treasury" },
  "freshness": { "available": true, "series": [/* one entry per series:
                 id, label, latestPeriod, nativeFrequency, observations,
                 retrievedAt, sources, status, unit — 60 entries */] }
}
```

Rules:

- **Cadence and alignment are separate.** Each series publishes its own
  `frequency` — the current publication is 35 annual, 20 daily and 5 monthly —
  while `alignment` (and the top-level `frequency` alias) states that points
  sit on calendar month-ends. An annual figure maps to 31 December of its
  year. Nothing is interpolated mid-period.
- `availableAt` is the later of the source's availability and the month-end
  anchor, so a point never claims to be visible before the date it is labelled.
- Each point carries `status` (`observed`, `revised`, `provisional`,
  `illustrative`) and a `revision` counter. Every point in the current
  publication is `observed`: all stored observations are final, validated and
  revision 0. A snapshot never relabels a provisional observation as final.
- A series with no real observations is still emitted with
  `status: "unavailable"` and empty `points` — currently `cn.fiscal_balance`
  and `jp.fiscal_balance`, so the publication reads 58 available of 60 — and
  the UI shows an empty state rather than a flat line at zero.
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
exit `2` (usage), `3` (lock held) and `4` (disk preflight failed) stay fatal. It
does **not** deploy: publishing needs hosting credentials that are not in this
repository. To complete the path, add the deployment step your host requires,
using a repository secret.

`npm run build` automatically runs `scripts/sync-snapshot.mjs`, which re-verifies
the manifest checksum and copies the snapshot into the build tree. A tampered
snapshot therefore fails the build instead of being published.

### OTRA Times newsroom

`otra_news` is a separate package with its own publication directory,
`snapshots/times/`. A news outage can never damage the financial snapshot, and
a financial failure cannot delete the last good newspaper.

```bash
otra-news refresh    # fetch feeds → validate → deduplicate → rank → publish
otra-news status    # last attempt, per-feed health, last good edition
otra-news validate  # re-validate latest.json against the editorial contract
otra-news images    # re-run Wikimedia Commons selection on the current edition
otra-news report    # counts for the audit
otra-news serve     # live JSON: /times/live.json (ETag, SWR), /times/status.json
otra-news daemon --interval 900   # 10–15 minute refresh loop
```

`serve` binds `127.0.0.1:8788` by default. `POST /times/refresh` is disabled
unless `TIMES_ALLOW_REFRESH=1` and `TIMES_REFRESH_TOKEN` is set; CORS is closed
unless `TIMES_ALLOWED_ORIGINS` lists exact origins. Feeds, ranking, image
policy and the static-host limitation are documented in
`../docs/TIMES_LIVE_EDITION.md`.

## Testing

```bash
pytest -q                    # 492 tests, fixtures only, no network or keys
pytest tests/test_security.py -q
python -m otra.cli doctor    # 7 operational preflight checks
```

Fixtures under `tests/fixtures/` are captured provider payloads, so adapters are
tested against real response shapes. Tests never require credentials.

## Known data limitations

| Gap | Effect | Status |
|---|---|---|
| Equity indices: two have a verified source, five dossiers stay illustrative | `sp-500`, `nasdaq-100`, `nifty-50`, `nikkei-225`, `stoxx-600` keep their illustrative label | FRED `SP500` and `NASDAQCOM` answered the official series API and `fredgraph.csv` on 2026-11-03 (daily close through 2026-11-02 / 2026-10-30) but are not integrated — and NASDAQ Composite is not the Nasdaq-100. NIFTY 50, Nikkei 225, STOXX Europe 600 and Nasdaq-100 have no verified free licensed source. Never substituted with a proxy |
| No live gold source | `/markets/gold` keeps its illustrative reference series | The LBMA fixing ids on FRED (`GOLDPMGBD228NLBM`, `GOLDAMGBD228NLBM`, `MKTGOLD`, `XAUUSD`) returned HTTP 404 from `fredgraph.csv` on 2026-11-03; `prices.lbma.org.uk/json/*.json` did not respond within 25 s from this environment. FRED `IQ12260` answers but its unit could not be established, so it was not ingested. A licensed feed is required |
| US inflation also has an annual World Bank series | The dossier and the real-rate signal use the monthly FRED CPI (`us.cpi_yoy`) instead, so `restrictive-rates` is dated to the latest matched month | Both series are published with their own unit and native frequency |
| Eurozone-wide growth/labour/credit not ingested | Eurozone maps inflation only (EA20 HICP); Germany's series is never used as a proxy | Documented |
| Credit is a level (% of GDP), not growth | The "private credit growth" dimension and its signal stay illustrative | Deliberate: never mislabel a level as a growth rate |
| House prices: source verified, integration not started | `housing-contraction` stays `Unavailable` | BIS dataflow `BIS:WS_SPP:1.0` answered HTTP 200 with quarterly YoY percent change on 2026-11-03; integrating needs an adapter, per-country jobs and a full re-ingest |
| China M2 | `liquidity-expansion` stays `Unavailable` | No verified growth-rate source located (indicator ids return 302 from the World Bank API) |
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
