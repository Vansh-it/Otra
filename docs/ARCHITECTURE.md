# OTRA architecture

OTRA is three things with deliberately separate lifecycles: a **static site**
(Astro + Svelte + TypeScript, rendered to `dist/` at build time), a **scheduled
data pipeline** (Python, DuckDB) that ingests public economic and market data
and publishes a checksummed JSON snapshot the site reads *while it is being
built*, and an optional **AI runtime** (`backend/src/otra_ai/`) that serves
explanations, streaming chat and speech from that same published snapshot.
There is no database service, no user account and no admin API: providers are
fetched by the pipeline, canonicalised into DuckDB,
translated into one frozen frontend contract (`snapshot.json` + `manifest.json`),
re-verified by `npm run data:sync`, and baked into the static bundle. Every
number the product shows is either a sourced observation carried through that
path with its provenance, or an explicitly labelled illustrative reference
series — never a mix, never a silent substitution, never a zero-filled gap.

```mermaid
flowchart TD
    P["Providers<br/>world_bank · us_treasury · bls · ecb · eurostat · coingecko · fred (keyed)"]
    P -->|"HTTPS GET"| F["Fetcher — otra/http.py<br/>TLS via certifi · URL/SSRF validation + DNS re-resolution<br/>size cap · bounded jittered retries · per-host pacing"]
    F --> R["Raw capture — otra/raw.py<br/>verbatim bytes + SHA-256 under backend/data/raw/"]
    R --> A["Adapters — otra/adapters/*<br/>bytes → canonical Observation records (validated)"]
    A --> D[("DuckDB — backend/data/otra.duckdb<br/>observations · series · meta (schema_version)")]
    D --> S["Snapshot builder — otra/snapshot.py<br/>+ derived layer (signals, yield curve, freshness)<br/>month-end alignment, atomic temp-file + rename"]
    S --> M["manifest.json — SHA-256 per file, written LAST"]
    M --> N["npm run data:sync — scripts/sync-snapshot.mjs<br/>re-hashes against manifest, then copies to<br/>src/data/generated/snapshot.json"]
    N --> B["npm run build (prebuild → data:sync)<br/>Astro static render"]
    B --> DF["dist/ — the static frontend"]

    C["CLI — otra-pipeline run<br/>ingest + publish under the advisory file lock"]
    C --> F
    C --> S
```

The pipeline entry point is `otra-pipeline` (`backend/src/otra/cli.py`):
`run` = ingest + publish under a non-blocking file lock; `ingest`, `publish`,
`verify`, `list-jobs`, `backup`, `restore` and `doctor` are the composable
pieces.

---

## 1. Repository layout

| Path | Contents |
|---|---|
| `backend/src/otra/` | The pipeline package: `cli.py` (subcommands, exit codes), `config.py` (settings, no secret defaults), `http.py` (single hardened fetcher), `pipeline.py` (fetch → capture → parse → store), `store.py` (DuckDB), `raw.py` (verbatim captures), `snapshot.py` (frontend contract + publication), `derived.py` (signals / yield curve / freshness), `signals.py`, `analytics.py`, `catalog.py` + `jobs.py` (job catalogue), `maintenance.py` (disk preflight, backup, restore), `scheduling.py` (file lock), `logging_setup.py` (JSON logs + masking), `observations.py` (canonical schema), `registry.py` (registry loader), `security/` (hashing, paths, URLs/SSRF, auth, sanitisation), `adapters/` (one parser per provider) |
| `backend/config/` | The JSON registries: `metrics.json` (every frontend data dependency → class/source/formula/gap) and `data_sources.json` (per-source transport, auth, tiers). Loaded and cross-validated by `registry.py` with Pydantic `extra="forbid"`, duplicate-id and status/evidence checks |
| `backend/src/otra_ai/` | The optional AI runtime: settings, provider chain, snapshot-grounded context, numeric-integrity guard, cache, limits, speech, FastAPI app |
| `backend/tests/` | pytest suite + `fixtures/` (real captured provider payloads); `test_ai.py` covers the AI runtime |
| `backend/snapshots/` | Published output: `snapshot.json` + `manifest.json` (tracked in git) |
| `backend/data/` | `otra.duckdb`, `raw/` captures, `otra.lock` (all gitignored except where noted) |
| `backend/logs/`, `backend/backups/` | Rotating JSON log; `otra-*.zip` backups (gitignored) |
| `backend/.env.example` | Annotated list of every setting/credential name (values empty) |
| `src/` | Astro site: `pages/`, `layouts/`, `components/`, `services/` (e.g. `signals.ts`), `calculations/` (frontend mirror of `analytics.py`), `data/` (hand-authored datasets + `generated/snapshot.json`, the synced copy), `types/`, `styles/` |
| `tests/` | Frontend `node:test` suites (`*.test.ts`) plus CDP browser harnesses (`*.mjs`, not part of `npm test`) |
| `scripts/` | `sync-snapshot.mjs` (verify + copy the snapshot), `secret-scan.mjs` (scan tracked files for credential shapes) |
| `docs/` | This file, `DEPLOYMENT.md`, `implementation/` (coverage and work logs) |
| `public/` | `_headers` (security headers for hosts that honour it), `favicon.svg`, `theme-boot.js` |
| Root config | `astro.config.mjs` (static output + per-page CSP), `package.json`, `tsconfig.json`, `eslint.config.js`, `.prettierrc.json` |
| Automation | `.github/workflows/refresh.yml` (daily pipeline → verify → build, never deploys), `.github/workflows/ci.yml` (secret scan, lint, typecheck, test, build, backend tests, verify, doctor, audits), `.github/dependabot.yml`, `.openai/hosting.json` (declares `dist` as the static directory) |

---

## 2. Storage and snapshot contract

### DuckDB tables (`backend/src/otra/store.py`)

| Table | Shape |
|---|---|
| `observations` | One row per canonical observation, mirroring `Observation` column-for-column: `series_id`, `entity`, `indicator`, `metric`, `period_start`, `period_end`, `value` (**`NULL` means missing, never 0**), `unit`, `frequency`, `status`, `validation`, `available_at`, `retrieved_at`, `source_id`, `source_series_id`, `provenance_url`, `raw_checksum`, `revision`, `notes`. Primary key `(series_id, period_start, period_end)` |
| `series` | Series descriptors: `series_id` PK, `name`, `entity`, `indicator`, `unit`, `frequency`, `source_id`, `source_series_id`, `attribution`, `docs_url` |
| `meta` | Key/value store; `schema_version` is written on every open |

Writes are parameterised upserts. An incoming row replaces an existing period
**only when `excluded.revision >= observations.revision`**, so an older pull can
never clobber a newer revision. Batches are validated first (`validate_collection`):
mixed units/frequencies, duplicate periods or illustrative-mixed-with-sourced are
rejected before a single row is written.

Schema versions: observations `SCHEMA_VERSION = 1` (integer), snapshot
`SCHEMA_VERSION = "1"` (string). A mismatch raises — there is no silent
reinterpretation (`store.verify_schema_version`, `snapshot.verify_snapshot`).

### Snapshot JSON top-level fields (`backend/snapshots/snapshot.json`)

| Field | Meaning |
|---|---|
| `schema_version` | `"1"` |
| `generated_at` | UTC timestamp, seconds precision |
| `frequency` | The **point-date grid** every series is anchored to (`"monthly"`). It is not a claim about any series' cadence |
| `alignment` | Same value, stated explicitly as the alignment choice (`"monthly"`) |
| `series[]` | One object per series: `id`, `label`, `unit`, `frequency` (provider-native cadence), `alignment`, `points[]`, `sourceIds[]`, `nativeFrequency` (string or list when rows are mixed), `status` (`available` / `unavailable`) |
| `points[]` | `date` (month-end anchor), `value`, `availableAt`, `sourceId`, `unit`, `status`, `revision` |
| `signals[]` | `id`, `name`, `economy`, `indicator`, `threshold`, `operator`, `unit`, `caveat`, `series[]`, `observedAt`, `sources[]`, `available`, `value`, `status`, `duration`, `percentile`, `strength`, `direction` |
| `yieldCurve` | `available`, `asOf`, `source`, `tenors[]`, `spread10y2y`, `spread10y3m`, `classification` |
| `freshness` | `available` + per-series recency block (`latestPeriod`, `observations`, `retrievedAt`, `nativeFrequency`, `sources`, `status`) — this drives the Sources page |

A series with no real observations is still emitted with `status: "unavailable"`
and an empty `points` list, so the UI renders an explicit empty state instead of
a flat line at zero.

### Manifest and checksum verification

- `write_snapshot` writes `snapshot.json` via temp-file + `rename`, then writes
  `backend/snapshots/manifest.json` **last**:
  `{ "algorithm": "sha256", "files": { "snapshot.json": "<hex>" }, "meta": { "schema_version": "1" } }`.
  A crash mid-publication can therefore never leave a manifest claiming files
  that were not fully written.
- `otra-pipeline verify` re-hashes every declared file, rejects a missing
  manifest, a mismatch, an unsupported algorithm and **any undeclared file** in
  the snapshot directory, and cross-checks the snapshot's own `schema_version`.
- `npm run data:sync` (`scripts/sync-snapshot.mjs`) independently re-hashes
  `snapshot.json` against `manifest.json` before copying it to
  `src/data/generated/snapshot.json`; it refuses on mismatch or malformed JSON
  and keeps the existing file. It runs automatically as `prebuild`, so a
  tampered snapshot fails the build instead of reaching the site. If no snapshot
  exists at all, it exits 0 and keeps the placeholder.

### Point-status decision table

`otra.snapshot.point_status` maps the canonical observation to one of the four
states the frontend understands:

| Canonical `status` | `revision` | `validation` | Published point `status` |
|---|---|---|---|
| `final` | `0` | not `failed` | `observed` |
| `final` | `> 0` | any | `revised` |
| `final` | `0` | `failed` | `provisional` |
| `provisional` | any | any | `provisional` |
| `illustrative` | any | any | `illustrative` |
| anything else / unknown | — | — | `provisional` (never promoted to `observed`) |

So: settled, validated, never revised → `observed`; actually revised → `revised`;
sourced but not settled, failed validation or unknown → `provisional`; synthetic
→ `illustrative`. Being *final* does not mean *revised*. The frontend loader
(`src/data/snapshot.ts`) passes these four states through unchanged and maps any
unrecognised value to `provisional`.

### One row wins — value and metadata together

When several observations collapse onto the same month-end slot, `_align`
returns the **payload of the winning row** together with its value.
`build_series` then takes `date`, `value`, `availableAt`, `sourceId`, `unit`,
`status` and `revision` from exactly that one observation. Metadata is never
taken from a different row than the value it describes: a point cannot carry
one provider's number with another provider's `sourceId`, or an old `availableAt`
next to a new value. `availableAt` is additionally floored at the anchor
(`max(available_at, anchor)`), so a point never claims to be visible before the
date it is labelled.

---

## 3. Cadence contract: `frequency` vs `alignment`

- **`frequency` (per series)** is the cadence the *provider* publishes at —
  `annual` for World Bank indicators, `daily` for the Treasury curve, ECB rate
  and CoinGecko, `monthly` for CPI, unemployment and HICP. It is computed from
  the stored rows (`primary_frequency`) and is never rewritten by publication.
- **`alignment` (per series and top-level)** is the month-end publication grid:
  points are dated on calendar month-ends so every series shares one axis and
  cross-series comparison is possible. An annual figure maps to 31 December of
  its year; nothing is interpolated mid-period; an unfinished calendar month is
  withheld so no future-dated point is ever published.
- **`nativeFrequency`** lists the native cadence(s) present when a series' rows
  are mixed (a single string, otherwise a list), so a consumer can always
  recover the provider's own cadence.

They are separate because the frozen frontend contract pins one shared grid,
while hiding the provider's cadence would be a lie about the data: an annual
World Bank print on the month-end axis is still annual. The alignment choice is
published explicitly (`alignment: "monthly"`) rather than being implied by
`frequency`, and `src/data/snapshot.ts` only falls back to the alignment grid
when a snapshot predates the native-frequency contract.

---

## 4. Signal reconciliation (pipeline publishes, browser adopts)

Two computations exist and are deliberately kept equivalent
(`backend/src/otra/signals.py` ↔ `src/services/signals.ts`):

1. **The pipeline publishes the reading.** `derived.build_signals` evaluates
   every rule in `config/metrics.json` over real stored observations in
   chronological order, and writes `value`, `status`, `duration`, `percentile`,
   `strength`, `direction`, `observedAt` and `sources` into the checksummed
   snapshot. `observedAt` is the latest period the inputs actually cover (for
   the real-rate signal, the last period *both* legs share — not the newest
   print of one leg).
2. **The browser adopts it under two conditions** (`signalReading` in
   `src/services/signals.ts`):
   - the Time Machine context date covers the reading —
     `observedAt === null || ctx.date >= observedAt`; and
   - every input series is **genuinely sourced** —
     `inputsSourced()` requires each input leg to carry a `sourceId` other than
     `otra-reference`.

When both hold, the published scalars win: the product must not display a
different answer from the one it publishes. When the context date is *earlier*
than `observedAt`, the browser computes the as-of reading locally over the same
sourced series (filtered by `available(raw, ctx)`), so a historical date reads
historically.

When the inputs are not sourced, or the pipeline has no reading
(`available === false` / `value === null`), the browser returns **`Unavailable`**
— never a number derived from the illustrative reference series. The pipeline
reports those signals as `Unavailable` too, so one screen never shows two
contradictory answers. A missing snapshot (fresh clone) falls back to local
computation over whatever is bundled, with the site's illustrative labels intact.

---

## 5. Security controls

All outbound traffic goes through one choke point, `otra.http.Fetcher`, so no
adapter can weaken the policy:

| Control | Implementation |
|---|---|
| TLS verification | An explicit `ssl` context built from the `certifi` CA bundle; there is **no parameter to disable it**. `ALLOW_INSECURE_URLS` defaults to `false` and exists only so tests can reach local fixtures — no production code sets it. Registry entries declare `transport.scheme: "https"` and `verify_tls: true`, and a validator rejects anything else |
| Outbound URL / SSRF validation | `security/urls.py:validate_outbound_url` requires HTTPS, rejects credentials in the URL, resolves DNS and rejects loopback / private / link-local / CGNAT / cloud-metadata addresses, with **DNS re-resolution at request time** to defeat rebinding; an optional host allowlist is supported. Redirects are **never followed** (`follow_redirects=False`), so a 302 cannot bypass the host policy and a 3xx is a hard failure |
| Response size caps | `HTTP_MAX_BYTES` (default `50000000`) enforced **while streaming**, so a hostile or broken endpoint cannot exhaust memory; exceeding it raises `ResponseTooLarge` |
| Bounded, jittered retries | `HTTP_RETRIES` (default `3` → at most 4 attempts) for transient conditions only (HTTP 429 and 5xx; other 4xx fail immediately). Backoff is `HTTP_BACKOFF_SECONDS × 2^attempt × (0.5 + random)` capped at 60 s, and a `Retry-After` header is honoured (also capped at 60 s) |
| Per-host request pacing | `HTTP_HOST_MIN_INTERVAL_SECONDS` (default `0.5`) spaces consecutive requests **to the same host**, including retries; `0` disables it. Different hosts are never coupled, so one slow provider does not slow the others |
| Secret masking in logs | `logging_setup.mask_secrets` / `_mask_text` masks PEM blocks, `Bearer`/`Basic` tokens, AWS key ids, `sk-`/`ghp_`-style keys and `api_key=…`-style assignments (last four characters kept). It is applied by **both** the JSON file formatter (`JsonFormatter`, `backend/logs/otra.log`) **and** the console formatter (`MaskingFormatter`) — the console sink masks the message and the rendered traceback on a copy of the record, so a stray `logger.info(f"api_key={key}")` cannot print in full on a terminal. `http.strip_secret_params` additionally redacts credential query parameters from every logged or raised URL |
| Content-type refusal | `validate_content_type` refuses HTML bodies (`text/html`, `application/xhtml+xml`, `*+html`) and binary bodies (`application/pdf`, archives, protobuf, wasm, `application/octet-stream`, `image/*`, `audio/*`, `video/*`) before any adapter sees the bytes; a present-but-wrong type against the job's declared expectations is also refused. A *missing* `Content-Type` is accepted because several providers omit it and the adapters validate the payload's own shape |
| Advisory file lock | `scheduling.FileLock` on `backend/data/otra.lock`: **non-blocking** (a held lock raises `LockHeld` immediately instead of queueing), **cross-platform** (`msvcrt.locking` on Windows, `fcntl.flock` elsewhere), **self-healing** (bound to the file descriptor, so a crashed run cannot leave a stale lock), and the lock file is removed on release |
| No HTTP service | OTRA has **no server**: static frontend plus batch pipeline. `config.py` states this deliberately — there are **no CORS, admin-token, admin-enabled or server rate-limit settings**, because such settings would imply an API that does not exist. `.env.example` repeats it and `backend/tests/test_config.py` asserts the absence of `admin_enabled` / `CORS_*` / `RATE_LIMIT_*` fields. `security/auth.py` ships a constant-time `TokenValidator` primitive for a future service, but no setting feeds it and no endpoint exists. (`pyproject.toml` lists `fastapi`/`uvicorn` as dependencies; nothing under `backend/src` imports them.) The only rate limiting in the codebase is the outbound host pacing above, and the only concurrency control is the pipeline lock |

Frontend boundary: `src/data/snapshot.ts` is the only module that reads
published data — it rejects non-finite numbers, requires ISO dates, strips
control characters and `<`/`>`, caps string lengths and drops unknown fields;
Astro/Svelte escape rendered text by default and no raw-HTML rendering is used
for external data.

---

## 6. Operational safeguards

| Safeguard | Behaviour |
|---|---|
| Disk preflight | `maintenance.require_free_space` refuses to start a run unless the data directory's volume has at least `MIN_FREE_BYTES` (200 MiB) free. `ingest` and `run` perform it before touching the network; failure exits with code **4** so a scheduler can tell "the machine cannot take this run" from "the data is bad" |
| Rotating logs | `configure_logging` installs a `RotatingFileHandler` on `backend/logs/otra.log` at 10 MiB with 9 backup generations (≤100 MiB worst case), one JSON object per line; nothing outside that rotated set is ever deleted |
| `otra-pipeline doctor` | One line per check, exit `0`/`1`: free space for `data`/`snapshot`/`logs`, log writability, store schema version, lock availability, snapshot manifest verification. Verified in this tree: 7 checks, all ok |
| `otra-pipeline backup` | Archives `data/` + `snapshots/` into a zip under `backend/backups/` while holding the pipeline lock, with a `manifest.json` carrying a SHA-256 and byte length per file; the archive is verified after writing and deleted if it fails. Excludes `.env`, `otra.lock` and `otra.duckdb.wal` (the store is checkpointed first, so the WAL is empty) |
| `otra-pipeline restore <archive> [--into DIR] [--apply]` | Verifies the archive manifest and per-file SHA-256 **and** the zip CRC before extracting anything, extracts to a scratch directory, re-hashes every file, and refuses unsafe member paths (zip-slip). Without `--apply` nothing existing is touched; with `--apply` each replaced directory is renamed aside to `<name>.pre-restore-<timestamp>` — **never deleted** — and the swap runs under the pipeline lock. `.env` is never read, archived or moved |

Exit codes (`backend/src/otra/cli.py`): `0` success, `1` partial failure or
failed verification, `2` usage/configuration error, `3` lock held, `4` disk
preflight failed.

Publication is atomic and fail-safe: a failed job is recorded and does not abort
the other jobs, each failed series keeps its last valid observations, and a run
where *every* job failed publishes nothing at all (still exiting `1`).

---

## 7. Testing

| Layer | Command | What it proves |
|---|---|---|
| Backend unit/integration | `pytest` in `backend/` (`testpaths = ["tests"]`, `-q`) | 458 tests across 16 files, fixtures only — **no network and no credentials required**. `test_security.py` (URL/SSRF rejection, path traversal, secret masking, constant-time token compare, hashing/manifest tamper detection), `test_http.py` (size cap, content-type refusal, retries, host pacing), `test_adapters*.py` / `test_fred.py` (real captured payloads, schema guards), `test_store.py` (idempotent revision-aware upserts, NULL ≠ 0), `test_snapshot.py` (alignment, point-status mapping, atomic + checksummed publication), `test_maintenance.py` (backup/restore verification, rename-aside), `test_cli.py` (subcommands and exit codes), `test_registry.py` / `test_derived.py` / `test_signals.py` (registry validation, derived layer, signal maths), `test_config.py` (fail-fast settings, absence of server settings) |
| Frontend unit | `npm test` → `node --import tsx --test tests/*.test.ts` | 72 tests: snapshot contract validation and sanitisation (`snapshot.test.ts` — four point states only, chronological gap-free points, `pointStatus` never invents `observed`), registry coverage of every market/economy/event/signal/lab and no registry source permitting plaintext HTTP (`registry.test.ts`), deterministic maths (`calculations.test.ts`), authored-vs-sourced content boundaries (`explanations.test.ts`) |
| Browser harnesses (manual) | `node tests/live-walkthrough.mjs`, `tests/gate-check.mjs`, `tests/deep-interactions.mjs` | Drive installed Chrome over CDP against a running dev server (`localhost::4173`); **not** part of `npm test` and not run by CI |
| Static gates | `npm run typecheck`, `npm run lint`, `npm run build`, `node scripts/secret-scan.mjs`, `otra-pipeline verify`, `otra-pipeline doctor` | Types/lint clean, production build (which re-verifies the snapshot via `prebuild`), no credential-shaped strings in tracked files, snapshot integrity, operational preflight |

Verified in this working tree while writing this document: `npm test` 72/72
passing, `npm run typecheck` 0 errors / 0 warnings, `npm run lint` clean,
`pytest` 458 collected with no failures, `python -m otra.cli verify` →
`snapshot verified`, `otra-pipeline doctor` → 7/7 checks ok. `npm ci`,
`npm run build` and `node scripts/secret-scan.mjs` were **not** re-run here —
see `DEPLOYMENT.md` for why and for the scan's current findings.
`VALIDATION.md` records earlier gate results with dates and command output.

---

## 8. Known limits and deliberate gaps

- **Annual-only World Bank history.** `adapters/world_bank.py` parses the v2
  indicator response into **annual** observations and never synthesises monthly
  points to fit the frontend's grid; growth/inflation/unemployment for the six
  World Bank economies are therefore annual series on the month-end axis
  (`nativeFrequency: "annual"`). Monthly depth comes only from providers that
  publish monthly (BLS, FRED CPI, Eurostat HICP).
- **CoinGecko 365-day window is honoured, not bypassed.** The Bitcoin job
  requests `days=365` (`catalog._coingecko_jobs` → `build_market_chart_url`),
  matching the documented public-API window; `docs/implementation/SERIES_COVERAGE.md`
  records it as "unchanged by design — the documented API limit is honoured,
  not bypassed". Older Bitcoin history is simply absent, never back-filled.
- **No equity or gold price series.** No licensed, redistribution-safe source
  is configured: the five equity dossiers stay explicitly illustrative, and
  `mkt.gold` is unavailable (FRED's LBMA fixing series was discontinued — HTTP
  400 "The series does not exist" — and LBMA's JSON rejects programmatic
  clients with 403). The registry lists the gap instead of substituting a proxy.
- **Provider-stale Eurostat HICP.** The published `ea20.hicp_inflation` series
  ends at `2025-12-31` in the current snapshot while daily series run to the
  present. `docs/implementation/SERIES_COVERAGE.md` records the check against
  the provider on 2026-11-03 (`OBS_PERIOD_OVERALL_LATEST=2025-12`,
  `updated=2026-02-06`): this is provider staleness, not an OTRA query bug, and
  the adapter's own contract is that "a provider that has not published the
  current month simply ends earlier and OTRA stores that honestly instead of
  back-filling it".
- **No release vintages (ALFRED).** `availableAt` is a conservative period end,
  not a true point-in-time release date, so the Time Machine's "Visible Then"
  view cannot claim point-in-time truth — disclosed in the UI and methodology.
- **Signals that stay `Unavailable` on purpose:** `credit-expansion` (the
  ingested credit series is a *level*, % of GDP, not a growth rate),
  `housing-contraction` (no property-price series) and `liquidity-expansion`
  (requires China M2; US M2 is not a substitute).
- **Registry-only sources:** BEA and GDELT have `data_sources.json` entries but
  no adapter and no job; IMF, ONS and Stooq were unreachable or bot-walled from
  the development environment. They are reported as unavailable rather than
  fabricated.
- **No HTTP service, therefore no auth, CORS or rate-limit surface** — see §5.
  This is deliberate, not an omission.
