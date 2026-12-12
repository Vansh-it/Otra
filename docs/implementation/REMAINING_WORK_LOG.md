# OTRA — Remaining Work Log

Execution log for the "complete remaining engineering work" assignment.
Updated throughout execution. All work is local; nothing is pushed, deployed
or purchased.

---

## Starting repository state (Phase Zero, verified 2026-10-31)

- Branch `main`, HEAD `32ca8d4` ("feat: current real-rate reading, resilient
  refresh, and lean page payloads"), working tree **clean**, up to date with
  `origin/main`. 14 commits total.
- No uncommitted pre-existing work; nothing to preserve.

### Recalculated figures (not the audit's historical numbers)

| Fact | Value | How verified |
|---|---|---|
| Backend tests | **407 passed** | `python -m pytest backend/tests -q` |
| Frontend tests | **59 passed** | `npm test` |
| Canonical series | **58** | `ObservationStore.series_descriptors()` |
| Canonical observations | **55,939** | sum of `read_series` rows |
| Native frequencies (store) | 33 annual, 20 daily, 5 monthly | descriptor histogram |
| Published series | **58** (all with points) | `backend/snapshots/snapshot.json` |
| Published points | **4,842** (month-end aligned) | snapshot parse |
| Snapshot latest date | **2026-10-31** | max point date |
| Published point statuses | all `revised` (100%) | snapshot parse |
| Signals published | 8 | snapshot parse |

### Confirmed defects (verified in source before touching anything)

1. **Frozen frontend date (Phase 1.1).** `src/calculations/index.ts` exports
   `AS_OF = '2025-06-30'`; `readContext()` rejects `t > '2025-06-30'`;
   `GlobalControls.svelte` uses it as the picker `max`; labs
   (`YieldCurve`, `CorrelationLab`, `Scanner`) hardcode `2025-06-30`.
   Published data runs through 2026-10-31 — the UI is frozen ~16 months back.
2. **Numeric sort in signal calculation (Phase 1.2).**
   `backend/src/otra/derived.py:156` does `values.sort()` (numeric) before
   `signal_reading()` takes `series[-1]` as "latest". Verified against store:
   Eurozone `disinflation` publishes **2.8** (the 2024-01 historical maximum)
   while the true latest observation is **2.0** (2025-12). `labour-softening`
   publishes 4.5 (max) instead of 4.2 (2026-09) with a meaningless
   duration of 27.
3. **Snapshot provenance mismatch (Phase 1.3).** `snapshot.py:144` selects the
   winning observation's *value* via `align_to_month_ends` (latest obs in the
   month) but the *source metadata* via `next(...)` (first obs in the month).
   With multiple daily observations per month, value and provenance refer to
   different observations.
4. **Frequency hardcoding (Phase 1.4).** `snapshot.py` publishes
   `frequency: 'monthly'` for every series (native frequency lives only in
   `nativeFrequency`); the frontend loader hardcodes `frequency: 'monthly'`
   too. Annual/daily series are described as monthly.
5. **Status semantics (Phase 1.5).** `point_status()` collapses
   final+validated → `revised` and everything else → `illustrative`; the
   frontend loader then maps *anything that is not `revised`* → `observed`
   (`snapshot.ts:110`), so an `illustrative` point would display as
   `observed`. Provisional/revised distinctions are lost.
6. **Console log masking (Phase 3.1).** `logging_setup.configure_logging()`
   masks secrets in the JSON file handler but the console handler prints the
   raw message.
7. **No content-type validation, no per-host rate limiting, publish path
   without the lock, misleading HTTP-service config fields** (Phases 3.2–3.4,
   3.5, 3.10).

### Baseline status

- Backend/frontend test suites green at start.
- `dist/` builds via `npm run build` (with `data:sync` checksum verification).
- Snapshot verifies against its manifest (`otra-pipeline verify`).

---

## Work log

### 2026-11-03 — independent re-audit of the sprint prompt

This entry records what the re-audit found **already implemented** in the
working tree, so the numbers above are no longer the record of the product.
Every row below was produced by running the command against this tree.

| Fact | Verified value | How |
|---|---|---|
| Backend tests | **407 passed**, 0 failed | `./.venv/Scripts/python.exe -m pytest -q` |
| Frontend tests | **72 passed**, 0 failed | `npm test` |
| Typecheck / lint | 0 errors, 0 warnings / clean | `npm run typecheck`, `npm run lint` |
| Production build | **107 pages** | `npm run build` |
| Canonical series / observations | **60 / 88,925** | `ObservationStore` walk |
| Native frequencies (store) | 2,376 annual, 3,103 monthly, 83,446 daily | same |
| Published series / points | **60 / 8,360** | snapshot parse |
| Snapshot latest date | **2026-10-31** | max point date |
| Published point statuses | **8,360 `observed`** | snapshot parse |
| Snapshot integrity | `snapshot verified` | `otra-pipeline verify` |
| Backend↔frontend snapshot parity | identical `generated_at`, 60 series, 8,360 points, identical signal values | JSON comparison |

Phase status after the re-audit:

* **P0 3.1–3.5 complete.** The `_FRONTEND_REVISED` `NameError` is gone; the
  constants are `FRONTEND_OBSERVED/REVISED/PROVISIONAL/ILLUSTRATIVE` and every
  reference resolves. Provenance is taken from the winning row (`_align` keeps
  the payload), native frequency is published per series with a separate
  `alignment`, the loader passes all four states through unchanged, and the
  signals read chronologically: `labour-softening` **4.2 @ 2026-09-30**,
  `disinflation` **2.0 @ 2025-12-31** — the values the earlier audit flagged.
* **P0 3.6 complete** for publication and parity; the live provider re-fetch was
  not re-run on 2026-11-03 (see `VALIDATION.md`).
* **P1 complete:** masked console formatter, content-type validation, per-host
  pacing, nested-safe publish lock, configuration documented as a static site
  plus pipeline (no CORS/admin/service rate limits), `maintenance.py`
  (disk preflight, bounded log rotation, verified backup/restore, atomic
  writes), and DNS-rebinding-aware URL validation.
* **P2 complete except equity indices and gold**, which remain owner decisions
  (Q1/Q2) and are recorded in `OWNER_ACTION_CHECKLIST.md`. World Bank history,
  BLS depth, Treasury depth, Eurostat depth and CoinGecko's documented 365-day
  limit are all reflected in the published data.
* **P3.2 complete:** crisis replays are visibly labelled "illustrative
  reconstruction, not actual historical prices" in `Replay.svelte`.
* **P3.1 (browser/E2E) not executed:** Playwright is not installed, so no
  browser-driven verification is claimed.
* **P4/P5 closed this pass:** `docs/DEPLOYMENT.md` and
  `docs/implementation/OWNER_ACTION_CHECKLIST.md` created; registry
  classifications corrected (yield curve is now published data, credit
  expansion is unsupported); README, SECURITY and VALIDATION counts refreshed
  to the values above.

Nothing was pushed, deployed, purchased or committed.

---

### 2026-11-03 — final completion sprint: hardening, verification, docs, CI

Every number below was copied from command output in this working tree.

**Data correctness (P0) — completed and re-verified.** Published point status
comes from `point_status()` (4 states; all stored observations are
final/validated/revision 0, so every published point reads `observed`),
provenance is taken from the winning aligned row, each series publishes its own
native `frequency` with a separate `alignment`, and the signal UI consumes the
published scalars (`labour-softening` 4.2 @ 2026-09-30, `disinflation` 2.0 @
2025-12-31).

**Backend hardening (P1).** Console and file sinks both mask secrets (rotation
bounded), `Content-Type` is validated before an adapter parses a body, outbound
requests are paced per provider host, `publish` runs under the lock, the unused
HTTP-service settings were removed and documented, and `maintenance.py` added
disk preflight (exit `4` before any network call), verified backup/restore
(never deletes — renames aside to `*.pre-restore-<ts>`) and `doctor`.

*P1 4.7 outcome (DNS/SSRF review).* `security/urls.py` enumerates **every**
`getaddrinfo` answer and rejects internal ranges, and the host allowlist, HTTPS
requirement, redirect refusal and size cap all hold. The review found that the
validated addresses are **not pinned into the socket** — httpx resolves again
when it dials — so the module docstring's rebinding claim was overstated and was
corrected, and the residual window is recorded as risk **A8** in `SECURITY.md`
(low: fixed provider allowlist, no user-influenced URLs).

**Data coverage (P2).** World Bank full history, BLS and Treasury 10-year
depth, Eurostat 360-period window (provider itself is frozen at `updated
2026-02-06` — a provider fact, not an OTRA defect), trade/fiscal wiring, and
`docs/implementation/SERIES_COVERAGE.md` recording all 60 series (43 wired, 17
unwired) plus every source probe: BIS `BIS:WS_SPP:1.0` reachable (housing, not
integrated), FRED `SP500`/`NASDAQCOM` reachable (equity, not integrated), FRED
LBMA ids 404 and LBMA's JSON unreachable from this environment (gold), World
Bank China-M2 indicator ids 302 (liquidity), gold `IQ12260` unit unestablished
→ deliberately not ingested.

**Pipeline re-run (P0 3.6 closed).** `otra-pipeline --log-level INFO run` on
2026-11-03: **56/56 jobs ok, 88,921 observations, 47 gaps, 0 failures**,
snapshot published (60 series), exit 0. The store holds **88,925 observations
across 60 series**; the snapshot publishes **60 series / 8,360 month-end
points**, all `observed`, `generated_at 2026-11-03T09:06:09+00:00`.
`otra-pipeline verify` and `npm run data:sync` (sha256 `7d748c5c10e5…`) both
succeed. The earlier "not re-fetched on 2026-11-03" statement is superseded.

**Browser verification (P3) — executed.** Four dependency-free CDP harnesses
drive the built site in headless Chrome against `npm run preview` (Playwright
was **not** installed):

| Harness | Scope | Result |
|---|---|---|
| `tests/live-walkthrough.mjs` | 30 routes × 6 widths (1920 → 1024) | **ALL CHECKS PASS** — no overflow, no console/page errors, every probe green |
| `tests/gate-check.mjs` | 1024 / 1023 / 900 / 375 px | **4/4** — gate absent at 1024, present and hiding `#main` below |
| `tests/deep-interactions.mjs` | search, Time Machine, Chronoscape deep link, speech | **10/10** |
| `tests/hydration-check.mjs` (new) | 8 signal detail pages, matrix, sources, replay labels, 404 | **41/41** |

Crisis replays were checked in the browser, not just in source: the replay page
renders "illustrative … not actual historical prices" and the dossier renders
"constructed values, not historical market observations".

One **probe** defect was found and fixed — not a product defect. The Yield Curve
Lab's `countryChange` probe read the first `.stat-row`, which is the published
US Treasury curve (economy-independent by design). Verified empirically in the
browser: switching the economy to Japan leaves row 0 unchanged and changes the
constructed curve's row from `-0.60 pp | Inverted | 553 months` to
`0.65 pp | Upward sloping | 0 months`. The probe now targets the constructed
row; the assertion still requires the value to change.

**Docs and CI (P4/P5).** `docs/ARCHITECTURE.md`, `docs/DEPLOYMENT.md`,
`README.md`, `SECURITY.md`, `VALIDATION.md`, `backend/README.md`,
`OWNER_ACTION_CHECKLIST.md` and `backend/config/metrics.json` gaps Q1/Q2/Q5/Q7
were brought in line with what was actually verified (test counts 459/72,
pipeline re-run, browser harnesses, FRED/BIS/LBMA probe results). New CI:
`.github/workflows/ci.yml` (secret scan → frontend → backend, `permissions:
contents: read`, never runs the pipeline, never reads a secret),
`.github/dependabot.yml`, `scripts/secret-scan.mjs` with a rule-scoped
`.github/secret-scan-allow.txt` (the `tracked-env-file` rule can never be
allowlisted). Both YAML files parse; **neither workflow has run on GitHub**.

**Two hardening fixes made in this pass.**

1. `ObservationStore._initialise()` used to overwrite any stored
   `schema_version` with the current one, silently relabelling an older
   database. It now reads the stored version first and raises on a mismatch;
   `test_a_store_from_a_different_schema_version_is_refused` covers it.
2. `fastapi` and `uvicorn` were declared dependencies but never imported
   anywhere in `src/` or `tests/` (grep-verified) — removed from
   `backend/pyproject.toml`, so CI no longer installs them.

**Final verification matrix (this pass).**

| Check | Result |
|---|---|
| Backend tests | **459 passed**, exit 0 (also from the repo root, as `refresh.yml` runs them) |
| Frontend tests / typecheck / lint | **72 passed** / 0 errors / clean |
| Production build | **107 pages**, exit 0 |
| `otra-pipeline verify` / `data:sync` | verified / 60 series copied (sha256 `7d748c5c10e5…`) |
| `python -m otra.cli doctor` | **7 of 7** checks passed |
| `node scripts/secret-scan.mjs` | clean, exit 0 (4 synthetic fixtures allowlisted) |
| Browser harnesses (4) | green — 180 route×width loads, 41 hydration assertions |
| `pip-audit` / `npm audit --audit-level=high` | no known vulnerabilities / 10 findings below high, exit 0 |

Nothing was pushed, deployed, purchased or committed.

## Remaining work

| Item | Why it is not done | Who |
|---|---|---|
| Equity index series (S&P 500, Nasdaq, NIFTY, Nikkei, STOXX) | S&P 500 and NASDAQ Composite verified reachable on FRED 2026-11-03 but not integrated; the rest have no verified source — gap Q1 | Owner |
| Gold series | FRED LBMA ids 404, LBMA's JSON unreachable from this environment; `IQ12260` unit unestablished — gap Q2 | Owner |
| House-price series (`housing-contraction`) | BIS `BIS:WS_SPP:1.0` verified reachable; needs an adapter, jobs and a re-ingest — gap Q5 | Owner |
| Browser/E2E in CI | Executed locally with 4 CDP harnesses (all green); Playwright is optional if you want it in CI | Either |
| CI workflows on GitHub | Written, parsed and every command reproduced locally; **never executed on GitHub** (nothing pushed) | Owner |
| Hosting, DNS, response headers on a real host, deployment | Explicitly out of scope; see the "Not verified" section of `docs/DEPLOYMENT.md` | Owner |
