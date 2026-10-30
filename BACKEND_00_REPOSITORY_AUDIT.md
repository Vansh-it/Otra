# BACKEND_00 — Repository Audit

**Repository:** `C:\Users\Vansh Chaurasiya\Otra`
**Branch:** `main` (tracking `origin/main`)
**Head commit:** `240cc77` — *Initial commit: Otra full frontend source*
**Audit date:** 2026-10-29
**Auditor:** automated repository inspection + executed checks

Every result below states how it was obtained. Anything not executed in this environment is labelled **UNVERIFIED**.

---

## 1. Method

| Command | Purpose |
|---|---|
| `git status --short --branch`, `git log`, `git diff` | working-tree state, history, uncommitted work |
| `npm test` | frontend unit tests |
| `npm run build` | production static build |
| `npm run typecheck` | Astro + Svelte diagnostics |
| `npm run lint` | ESLint |
| `npm audit` | Node dependency vulnerabilities |
| `git grep` secret patterns + `dist/` scan | committed-secret scan |
| Python HTTPS probes against official endpoints | live source verification |
| `backend\.venv\Scripts\python.exe -m pytest` | backend tests |

---

## 2. Verified baseline

| Check | Result | Status |
|---|---|---|
| `npm test` | **45 passed / 0 failed** | VERIFIED |
| `npm run build` | **107 pages built** in ~4–7 s | VERIFIED |
| `npm run typecheck` | **0 errors, 0 warnings**, 1 pre-existing ESLint config deprecation *hint* | VERIFIED |
| `npm run lint` | **clean** (no output) | VERIFIED |
| Backend `pytest` | **401 passed** | VERIFIED |
| `npm audit` | **4 → 3 vulnerabilities** after remediation | VERIFIED |
| Committed secrets | **none found** | VERIFIED |
| `dist/` secret patterns | **none found** | VERIFIED |

### Uncommitted work present at audit time (PRESERVED, not reverted)

```
 M package.json        Astro ^5.13.0 → ^7.4.4, @astrojs/svelte ^7.1.0 → ^9.1.2,
 M package-lock.json   @astrojs/check ^0.9.4 → ^0.9.12
```

This Astro 5→7 upgrade was **already present** and is treated as owner work. The build,
typecheck and tests above all pass *with* it, so it is retained.

---

## 3. Project structure (actual)

```
Otra/
├─ astro.config.mjs        Astro 7, integrations:[svelte], output:'static'
├─ package.json            "otra-observatory" v1.0.0, Node >=22
├─ tsconfig.json, eslint.config.js, .prettierrc.json
├─ .gitignore              secrets + generated output
├─ .openai/hosting.json    static deployment: { "directory": "dist" }
├─ README.md, VALIDATION.md
├─ src/
│  ├─ pages/               22 Astro templates → 107 static routes
│  ├─ components/          40 Svelte/Astro components (charts, labs, signals, history…)
│  ├─ data/                markets, economies, history, editorial, explanations, glossary
│  ├─ calculations/        index.ts — deterministic math used everywhere
│  ├─ services/            context, signals, explanations, speech
│  ├─ layouts/, styles/, types/
├─ tests/                  2 unit suites (45 tests) + 3 browser scripts
├─ public/, dist/ (generated, gitignored)
└─ backend/                ← NEW in this implementation
   ├─ pyproject.toml, .env.example, .venv/ (gitignored)
   ├─ src/otra/            config, logging, security, sources, storage, analytics…
   └─ tests/               71 tests
```

**No Python code, database, `.env`, scheduler, or API existed before this work.**

---

## 4. Frontend architecture and data flow

Astro renders every route to static HTML; Svelte hydrates interactive islands; Highcharts
draws the charts. **There is no runtime server and no data fetching anywhere in `src/`.**

```
src/data/*.ts  ──synthetic──▶  makeSeries()
      │
      ▼
src/calculations/index.ts  (returns, vol, drawdown, correlation, percentile, similarity…)
      │
      ▼
src/services/{signals,context,explanations,speech}.ts
      │
      ▼
components → static HTML/JSON payload
```

**Time Machine contract:** URL params `t` (observation date) and `mode` (`then` | `later`),
parsed by `readContext()`, filtered by `available()` using each point's `availableAt`.
Reference date `AS_OF = '2025-06-30'`; accepted range 1929-01-01 … 2025-06-30.

**Canonical types** (`src/types/index.ts`):

```ts
Point  { date, value, availableAt, sourceId, unit, status: 'illustrative' | 'revised' }
Series { id, label, unit, frequency: 'monthly', points, sourceIds }
Market / Economy / Crisis / ReplayFrame / Signal / Article / Edition / Source
```

Note `frequency` is the **literal `'monthly'`** — a real-data integration must either emit
month-end-aligned points or extend this type (documented in BACKEND_01).

---

## 5. Data inventory — what exists today

| Asset | Count | Origin | Classification |
|---|---|---|---|
| Market series | 10 × 126 monthly points | `makeSeries()` sine/Gaussian synthesis | **Illustrative** |
| Economy indicators | 6 × 10 dimensions × 126 points | `makeSeries()` with Gaussian event bumps | **Illustrative** |
| Historical events | 13, each with 7 frames | authored prose + `value[i] + (k%3)*i` | **Curated prose + synthetic paths** |
| Signals | 8 threshold rules | authored thresholds, computed on illustrative data | **Derived (on illustrative inputs)** |
| OTRA Times | 5 editions → 15 articles | generated from event prose | **Editorial** |
| Explanations | 33 section IDs × 3 depths | authored | **Editorial** |
| Research reports | authored supported topics | `ResearchWorkbench.svelte` | **Editorial** |
| Yield-curve Lab | 7 tenors | policy-rate ± fixed offsets (disclosed in `methodology.astro`) | **Illustrative / synthetic** |
| Sources page | 5 providers, all "not ingested" | `editorial.ts` | **Reference only** |

**Every `Point` carries `status: 'illustrative'` and `sourceId: 'otra-reference'`.** This is
honest labelling already present in the product and must be preserved for anything not yet
replaced by real data.

### Frontend dependency surface (verified by import graph)

- **Consumers of `data/`:** `Layout.astro`, `index.astro`, `showcase.astro`, `sources.astro`,
  `world.astro`, all 6 route groups (`markets`, `economies`, `history`, `labs`, `signals`,
  `times`), `Edition.astro`, `ResearchWorkbench`, `Chronoscape`, `Replay`.
- **Consumers of `calculations/`:** 28 modules — all 6 Labs, all market components, all
  economy components, all signal components, Compare, Research, Chronoscape, Replay.

This import graph **is** the data-dependency inventory that BACKEND_01 maps to sources.

---

## 6. Deployment assumptions

- `.openai/hosting.json` publishes **static `dist/`** (`project_id: appgprj_6ab0…`).
- Consequence: **no always-on process exists.** A scheduled Python job writing files does
  not, by itself, update the live site; the publication path must run *pipeline → snapshots →
  `npm run build` → deploy*.
- Therefore the default integration mode is **snapshot-first** (precomputed JSON ingested by
  the static build), with a FastAPI service only where dynamic queries genuinely need it.

---

## 7. Security posture at audit time

| Area | Finding | Status |
|---|---|---|
| Committed secrets | no `api_key=…`, no `AKIA…`, no PEM blocks | VERIFIED clean |
| `dist/` secrets | no key/token patterns in HTML/JS/CSS | VERIFIED clean |
| `.gitignore` | covered `.env`, `.env.*`, `node_modules`, `dist` | VERIFIED — **but did not cover `*.pem`, `*.key`, `backend/.venv`, `backend/data/raw`, `backend/logs`** → fixed |
| `npm audit` | **1 HIGH** — Highcharts 12.0.0–12.6.1 `javascript:` URL in `xlink:href` (GHSA-mw4f-gj5x-6xr4); **3 LOW** — `deepmerge` prototype poisoning via `@sveltejs/vite-plugin-svelte` | HIGH **remediated** (12.6.1 → 12.6.2); LOW **accepted** (see §9) |
| `pip-audit` | run after backend deps installed | see §8 |
| Auth / rate limiting / CSP | none — no server existed | addressed by Stage 1 + Stage 7 |

---

## 8. Verified source reachability (live probes, 2026-10-29)

Probed with Python `urllib` + `certifi` CA bundle, TLS verification enabled.

| Source | Result | Evidence |
|---|---|---|
| **World Bank** | ✅ 200 | `NY.GDP.MKTP.KD.ZG`, US 2025, JSON |
| **US Treasury** | ✅ 200 | daily yield CSV, latest **2026-10-28**, maturities 1M–30Y incl. 2M, 3M, 10Y, 20Y, 30Y |
| **ECB (SDW)** | ✅ 200 | `EXR/D.USD.EUR.SP00.A` CSV w/ full metadata columns |
| **BLS public v2** | ✅ 200 | `LNS14000000` unemployment, JSON |
| **CoinGecko** | ✅ 200 | `market_chart` JSON (no key at public rate limit) |
| **GDELT DOC 2.0** | ✅ 200 | `artlist` JSON |
| **Eurostat** | ✅ 200 | *only* with `certifi` CA bundle — plain `ssl` failed `CERTIFICATE_VERIFY_FAILED` |
| **FRED** | ⚠️ 400 | `"Variable api_key is not set"` → **key genuinely required**, endpoint reachable |
| **BEA** | ⚠️ 200 empty | requires valid `UserID` |
| **BIS** | ⚠️ 400 | reachable; **my query identifiers were wrong** — not yet corrected |
| **OECD** | ⚠️ 500 | reachable; **my query was wrong** — not yet corrected |
| **IMF** `dataservices.imf.org` | ❌ DNS fail | host does not resolve from this environment |
| **ONS** `beta.api.ons.gov.uk` | ❌ DNS fail | host does not resolve from this environment |
| **Stooq** | ❌ bot wall | returns a JavaScript challenge page, not CSV — **unusable for plain download** |

**Environment quirks recorded:** Windows PowerShell `Invoke-WebRequest` fails in
non-interactive mode (use Python); `ssl` needs `certifi.where()` for EU chains.

---

## 9. Risks and accepted issues

| # | Risk | Severity | Handling |
|---|---|---|---|
| R1 | **Frequency contract**: frontend pins `frequency: 'monthly'` and 126 monthly points | High | Backend emits month-end-aligned series for the frozen contract; type extension deferred (BACKEND_01) |
| R2 | **No vintage data**: `availableAt == date` everywhere | High | "Visible Then" cannot be claimed as point-in-time truth; disclose unless ALFRED vintages are adopted |
| R3 | **Equity-index gap**: no verified free daily source for NIFTY / Nikkei / STOXX (Stooq blocked, IMF/ONS unreachable) | High | Marked **unsupported** in BACKEND_01 until a licensed source is verified — never substituted |
| R4 | **`deepmerge` low-severity advisory** (GHSA-gcqx-w48m-w2h4) | Low | **Accepted**: fix requires `@astrojs/svelte@0.1.2` (a breaking downgrade of a core build dependency). It is a build-time transitive dependency of `@sveltejs/vite-plugin-svelte`, not present in the browser bundle. Documented in SECURITY.md |
| R5 | **Free-tier terms change without notice** (FRED, CoinGecko, OECD ~60/hr) | Medium | Document per source; quota-aware scheduling; never promise permanence |
| R6 | **Static hosting does not auto-publish pipeline output** | High | Pipeline must produce snapshots *and* drive `npm run build` + deploy; full path documented in Stage 10 |
| R7 | **Python 3.14** (not 3.12) | Low | Verified all wheels available; tests run on 3.14.7 |
| R8 | `VALIDATION.md` claims 32 tests; actual is **45** | Low | Documentation drift — corrected during Stage 12 |

---

## 10. Recommended implementation sequence

Executed in this run; the plan is reproduced for traceability.

| Stage | Scope | Status |
|---|---|---|
| 0 | Audit, baseline, secret scan, source reachability | ✅ this document |
| 1 | Backend foundation: config, logging, **security module**, `.env.example`, ignore rules | ✅ |
| 2 | Canonical model, DuckDB storage, integrity hashes, atomic snapshot publish | ✅ |
| 3 | Core adapters: World Bank, US Treasury, ECB, BLS, Eurostat, CoinGecko, FRED | ✅ (FRED fixture-tested; needs a key live) |
| 4 | Extended macro adapters justified by BACKEND_01 | 🟡 six economies × six indicators; no Eurozone-wide growth/labour/credit |
| 5 | Market-data layer + honest gaps | 🟡 Bitcoin + US 10Y sourced; five indices documented unsupported; gold/WTI/DXY key-gated |
| 6 | Deterministic analytics engine | 🟡 returns, drawdowns, volatility, correlation, percentile, similarity, signals, yield spreads, freshness |
| 7 | Frontend integration + CSP | ✅ snapshot loader, market/economy/signal/curve wiring, provenance page, CSP, sanitisation |
| 8 | Historical intelligence | 🟡 authored dossiers and replays preserved and disclosed; no data-driven replay paths |
| 9 | Research + optional AI layer | ❌ authored research only; no LLM layer (intentionally optional) |
| 10 | Automation, checksums, publication path | 🟡 CLI + lock + manifest + workflow; deploy step needs hosting credentials |
| 11 | Security audit & hardening verification | ✅ SECURITY.md, audits, secret scan, CSP verification |
| 12 | Final integration audit + report | ✅ `VALIDATION.md` |

---

## 11. Explicit non-findings

- No pre-existing backend, API client, database, cache or scheduled job was found.
- No `.env` or credential file existed (nothing to remediate).
- No authentication layer exists; the application is entirely static at this stage.
- I did **not** verify the previously claimed 174-combination browser walkthrough or the
  5,216-link static audit — those are **UNVERIFIED** in this environment.
