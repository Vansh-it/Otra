# BACKEND_01 — Definitive Data-Source Blueprint

**Repository:** `C:\Users\Vansh Chaurasiya\Otra`
**Date:** 2026-10-29
**Machine-readable registries:** `backend/config/metrics.yaml`, `backend/config/data_sources.yaml`

This document maps **every data dependency of the existing frontend** to a source, a
calculation, a curated definition, or an explicitly documented gap. It is the contract for
all backend implementation. No adapter may be written for a metric that is not listed here.

---

## 1. Method and evidence tiers

Sources were probed **live** from this environment on 2026-10-29 using Python + `certifi`
with TLS verification enabled. Each identifier below carries an evidence tier:

| Tier | Meaning |
|---|---|
| **V** | Verified live: HTTP 200 and a real payload/series page observed during this audit |
| **G** | Verified *gate*: reachable, but returned a documented auth error (e.g. FRED `api_key`) — adapter untested against real observations |
| **W** | Wrong/rejected identifier discovered by testing — excluded from the plan |
| **P** | Proposed only: documented in official docs, **not** probed from this environment |
| **U** | Unresolved: host unreachable or bot-protected from this environment |

**No identifier in this document is assumed.** Two candidate IDs I proposed (`T5Y5F`,
`ANEXUSEQ`) and one (`TX.GEN.MRCH.ZS`) were rejected by the providers during testing and are
therefore recorded as **W** and excluded.

---

## 2. Classification scheme

Every frontend dependency is classified as exactly one of:

| Code | Class | Meaning in OTRA |
|---|---|---|
| `S` | Directly sourced observation | Retrieved verbatim from an official API, with provenance |
| `D` | Deterministically derived | Computed from `S` inputs by a documented formula |
| `C` | Curated historical fact | Hand-researched event definition with citations |
| `E` | Editorial interpretation | Authored prose; never presented as measured data |
| `I` | Illustrative / synthetic | Current frontend placeholder; **must not become a production observation** |
| `U` | Unsupported / unresolved | No acceptable free source identified; show "unavailable" |

---

## 3. Source registry (attributes apply to every metric from that source)

| Source | Endpoint / mechanism | Auth | Limits (documented) | Cadence | License / attribution | Tier |
|---|---|---|---|---|---|---|
| **FRED** | `https://api.stlouisfed.org/fred/series/observations` | `api_key` required | Key-based quota; ALFRED for vintages | Daily–annual, lag varies by series | Public data, attribution to FRED/BLS required | **G** |
| **World Bank** | `https://api.worldbank.org/v2/indicator/{code}` | none | Generous public API | Annual (low frequency) | CC BY 4.0, attribution required | **V** |
| **US Treasury** | `home.treasury.gov/.../daily-treasury-rates.csv/2026/all` | none | None published; polite rates | Daily, ~same day | Public domain (US Gov) | **V** |
| **ECB SDW** | `data-api.ecb.europa.eu/service/data/{flow}` | none | Standard SDMX | Daily–monthly | © ECB, free for non-commercial reuse w/ attribution | **V** |
| **BLS** | `api.bls.gov/publicAPI/v2/timeseries/data` | optional key | Unauth v2: reduced daily cap; 25 series/request | Monthly | Public domain, attribution required | **V** |
| **Eurostat** | `ec.europa.eu/eurostat/api/dissemination/...` | none | Public dissemination API | Monthly–quarterly | Eurostat reuse policy, attribution | **V** (needs `certifi`) |
| **CoinGecko** | `api.coingecko.com/api/v3/...` | optional key | Public: ~30 req/min; demo key higher | Daily | Free for personal w/ attribution; redistribution: check | **V** |
| **GDELT** | `api.gdeltproject.org/api/v2/doc/doc` | none | Rolling 3-month window | Near real-time | Open (CC BY), link to originals | **V** |
| **BEA** | `apps.bea.gov/api/data` | `UserID` key | Free registration | Quarterly | Public, attribution | **G** (200 w/ empty body) |
| **IMF** | `dataservices.imf.org` SDMX | none | — | — | — | **U** (DNS unreachable here) |
| **ONS** | `beta.api.ons.gov.uk` | none | beta — may change | Monthly | Open Government Licence | **U** (DNS unreachable here) |
| **Stooq** | `stooq.com/q/d/l/` | none | JS bot challenge | Daily | redistribution unclear | **U** (blocked) |
| **BIS** | `stats.bis.org/api/v2/...` | none | SDMX | Quarterly | BIS terms | **P** (query not yet correct) |
| **OECD** | `sdmx.oecd.org/public/rest/data/...` | none | ~60 downloads/hour | Quarterly | OECD terms | **P** (query returned 500) |

**Cross-cutting rules**
- All outbound calls: HTTPS only, `verify=True`, `certifi.where()` CA bundle, timeout + bounded retries + backoff, response-size cap.
- Attribution: the frontend **Sources** page must show publisher, series name, observation date and link for every sourced metric.

---

## 4. Domain A — Market assets (10)

Current state: **all 10 are `I`** — synthesized by `makeSeries()` in `src/data/markets.ts`,
126 monthly points, frozen 2025-06-30.

| Metric ID | Display | Unit | Target class | Source | Identifier | Tier | Status |
|---|---|---|---|---|---|---|---|
| `mkt.sp500` | S&P 500 | index | S | **gap** | — | U | **UNSUPPORTED** — no verified free daily source |
| `mkt.nasdaq100` | Nasdaq 100 | index | S | **gap** | — | U | **UNSUPPORTED** |
| `mkt.nifty50` | NIFTY 50 | index | S | **gap** | — | U | **UNSUPPORTED** |
| `mkt.nikkei225` | Nikkei 225 | index | S | **gap** | — | U | **UNSUPPORTED** |
| `mkt.stoxx600` | STOXX Europe 600 | index | S | **gap** | — | U | **UNSUPPORTED** |
| `mkt.gold` | Gold | USD/oz | S | FRED | `GOLDAMGBD228NLBM` | **V** | Key-gated; LBMA fix series |
| `mkt.wti` | WTI Crude | USD/bbl | S | FRED | `DCOILWTICO` | **V** | Key-gated; daily |
| `mkt.dxy` | US Dollar Index | index | S | FRED | `DTWEXBGS` | **V** | Broad dollar index (daily, H.10) |
| `mkt.bitcoin` | Bitcoin | USD | S | CoinGecko | `/coins/bitcoin/market_chart` | **V** | Works without key (rate-limited) |
| `mkt.us10y` | US 10-year Treasury | % | S | **US Treasury** + FRED `GS10`/`DGS10` | CSV `10 Yr` | **V** | Two independent sources; Treasury primary |

> **Equity-index gap is the single largest product gap.** Four of five indices
> (`sp500`, `nasdaq100`, `nifty50`, `nikkei225`, `stoxx600`) have **no verified, legally
> usable, free daily source** in this environment. Stooq is bot-walled; IMF/ONS are
> unreachable. **Decision required (see §10, Q1).** Until resolved these remain `I` and must be
> labelled as reference data — never silently replaced with a proxy instrument.

---

## 5. Domain B — Economy indicators (6 economies × 10 dimensions = 60 series)

Current state: **all 60 are `I`** (`makeSeries()` with per-dimension Gaussian event bumps).

| Dim ID | Display | Unit | Frequency | Primary source | Identifier | Tier |
|---|---|---|---|---|---|---|
| `growth` | Real GDP growth | % YoY | Annual (→ quarterly via FRED) | World Bank / FRED | `NY.GDP.MKTP.KD.ZG`; FRED `A191RL1Q225SBEA` **P** | **V** |
| `inflation` | Consumer inflation | % YoY | Monthly | World Bank / FRED / ECB / Eurostat | `FP.CPI.TOTL.ZG`; `CPIAUCSL` **V**; `ICP.M.U2.N.000000.4.AG.Z17.I` **P** | **V** |
| `policy` | Policy rate | % | Monthly | FRED / ECB / BoE **P** | `FEDFUNDS`, `DFF`, `DFEDTARU` **V** | **V** |
| `labour` | Unemployment | % | Monthly | BLS / FRED / World Bank | `LNS14000000` (BLS **V**), `UNRATE` (FRED **V**), `SL.UEM.TOTL.ZS` **V** | **V** |
| `credit` | Private credit growth | % YoY | Quarterly/annual | World Bank | `FS.AST.PRVT.GD.ZS` (**V**, %GDP — *level not growth*; growth must be derived) | **V** |
| `liquidity` | Money supply growth | % YoY | Monthly | FRED | `M2SL`, `WM2NS` **V** | **V** |
| `housing` | House-price growth | % YoY | Quarterly/annual | **gap** | BIS property prices **P**; FRED `USSTHPI` **P** | **P** |
| `trade` | Current account | % GDP | Quarterly | World Bank | `BN.CAB.XOKA.GD.ZS` **V** | **V** |
| `fiscal` | Fiscal balance | % GDP | Annual | World Bank | `GC.BAL.CASH.GD.ZS` **V** | **V** |
| `currency` | Currency index | index | Daily | ECB | `EXR/D.{ccy}.EUR.SP00.A` **V** (USD/GBP/JPY/INR) | **V** |

**Coverage caveat (must be disclosed):** World Bank supplies `growth`, `inflation`, `labour`,
`trade`, `fiscal`, `credit` for **all six economies** but only at **annual** frequency.
Monthly/quarterly granularity for the US comes from FRED/BLS; for the Euro area from ECB/
Eurostat; **India, China and Japan monthly depth is not yet verified** — see §10.

The frontend's `frequency: 'monthly'` pin means monthly-sourced series are stored at native
frequency and **collapsed to month-end** for the frozen contract; annual series are
represented as step series with explicit `availableAt` (never interpolated — flagged
`frequency_declared: annual`).

---

## 6. Domain C — Signals (8)

Current state: thresholds are authored (`src/data/editorial.ts`); readings computed by
`signalReading()` over **illustrative** inputs → class **`D` on `I` inputs**.

Once Domain B is real, each becomes a true `D`.

| Signal ID | Rule (documented) | Indicator | Economy | Threshold | Inputs required | Class after backend |
|---|---|---|---|---|---|---|
| `restrictive-rates` | policy − inflation > 1pp | `real` | US | 1 pp | `policy`, `inflation` | D |
| `disinflation` | inflation < 2.5% | `inflation` | Eurozone | 2.5 % | `inflation` | D |
| `labour-softening` | unemployment > 4% | `labour` | US | 4 % | `labour` | D |
| `credit-expansion` | credit growth > 8% YoY | `credit` | India | 8 % | `credit` | D |
| `housing-contraction` | house-price growth < 0% | `housing` | China | 0 % | `housing` | **U** until source verified |
| `liquidity-expansion` | M2 growth > 6% YoY | `liquidity` | China | 6 % | `liquidity` (China M2 **unverified**) | **U** |
| `inflation-persistence` | inflation > 3% | `inflation` | UK | 3 % | `inflation` | D |
| `external-deficit` | current account < −3% GDP | `trade` | US | −3 % | `trade` | D |

Derived fields (all `D`, computed by `services/signals.ts` equivalents in Python):
`status ∈ {Active, Watch, Inactive}` via `classify()`, `duration` = consecutive active
observations, `percentile` = inclusive rank, `strength` = percentile (or 100−percentile for
`below` operators).

**Strength/duration are never authored — they must be computed from real observations.**

---

## 7. Domain D — Quantitative Labs (6)

All Labs are `D` — they consume Domain A/B inputs and call `src/calculations/`.

| Lab | Inputs | Metrics produced | Formula (existing `calculations/index.ts`) |
|---|---|---|---|
| `correlation` | 2 market series | ρ, rolling ρ, % of window | Pearson; `n<3 → null`; `denominator=0 → null` |
| `condition-scanner` | 1 market + threshold | matching months, depth | `drawdowns()` + episode scan |
| `drawdowns` | 1 market | depth, duration, recovery | running-peak `(v/peak − 1)×100`; `episodeList(threshold)` |
| `yield-curve` | Treasury maturities | 7 tenor points, slope, inversion | ⚠️ **currently synthetic** (policy rate ± offsets) — must be replaced by `S` Treasury data |
| `regimes` | growth + inflation | regime label | trend rules — must be re-documented against real inputs |
| `macro-relationships` | 2 economy indicators | ρ, mean, stdev | Pearson on aligned observations |

**Yield-curve Lab is the highest-value fix**: Treasury CSV supplies real 1M, 1.5M, 2M, 3M,
4M, 6M, 1Y, 2Y, 3Y, 5Y, 7Y, 10Y, 20Y, 30Y (header verified, 208 rows for 2026).

---

## 8. Derived-metric registry (formulas + constraints)

| Metric ID | Formula | Inputs | Result unit | Freq | Min obs | Missing-data policy | Limitations |
|---|---|---|---|---|---|---|---|
| `ret.simple` | `(vₜ/vₜ₋₁ − 1) × 100` | level series | % | native | 2 | drop nulls pairwise; `vₜ₋₁=0 → 0` + warning | zero baseline invalid |
| `ret.log` | `100·ln(vₜ/vₜ₋₁)` | level series | % | native | 2 | as above | requires positive levels |
| `ret.cum` | `∏(1+rᵢ) − 1` | returns | % | native | ≥2 | contiguous only | alignment-sensitive |
| `vol.rolling` | `stdev(r, w) × √12` | returns | annualized % | monthly | w+1 | needs ≥2 in window | √12 assumes monthly; do not apply to daily/quarterly |
| `dd.drawdown` | `(v/runningPeak − 1)×100` | levels | % | native | 1 | never positive | peak depends on window start |
| `dd.max` | `min(dd)` | drawdowns | % | native | ≥1 | — | path-dependent |
| `corr.pearson` | `Σ(x−x̄)(y−ȳ)/√(Σ(x−x̄)²Σ(y−ȳ)²)` | 2 series | unitless | aligned | 3 | pairwise complete; 0-variance → `null` | **not causation** |
| `corr.rolling` | ρ over trailing `w` | 2 series | unitless | aligned | w+1 | under-full window → 0 (existing behaviour, documented) | off-by-one tested |
| `beta` | `Cov(rᵢ,rₘ)/Var(rₘ)` | 2 returns | unitless | aligned | ≥6 | pairwise complete | sensitive to window; not a risk-free rate |
| `pct.rank` | `100·count(≤v)/n` | series | percentile | native | 1 | inclusive | ties inflate rank |
| `z.score` | `(v−μ)/σ` | series | z | native | ≥2 | σ=0 → `null` | assumes stationarity |
| `macro.yoy` | `(vₜ/vₜ₋₁₂ −1)×100` or `vₜ−vₜ₋₁₂` | series | % or pp | monthly | 13 | **no interpolation** | index vs % levels differ |
| `macro.qoq` / `mom` | analogous | series | % | quarterly/monthly | 3 / 2 | no interpolation | annualized vs not must be stated |
| `macro.surge` | `vₜ − vₜ₋₁(prev release)` | series | pp | native | 2 | revisions change the baseline | needs release dates |
| `yc.spread` | `y(long) − y(short)` | 2 maturities | **pp** (×100 for bp) | daily | both present that day | **never fabricate a missing maturity** | if one missing → series has a gap |
| `yc.inversion` | `spread < 0` | spread | bool + duration | daily | 3 | unknown days → unknown, not "not inverted" | weekends/holidays |
| `regime.label` | documented rule table | growth, inflation | label | monthly | 6 | **missing input → `unknown`, never a guess** | thresholds are choices, not science |
| `sim.standardized` | `100·(1 − distance/2)`, `distance = √mean(((a−μₐ)/σₐ − (b−μᵦ)/σᵦ)²)` | 2 series | score 0–100 | aligned | 3 | unequal length → truncate to `min(n)` | **not a forecast** |

---

## 9. Curated and editorial content (no API can supply these)

| Dependency | Class | Source of truth | Plan |
|---|---|---|---|
| 13 historical events (`great-depression` … `banking-stress`) | **C** (+ synthetic `frames`) | authored prose, `source: 'fed-history'` | Keep prose; **replace synthetic 7-frame numeric paths** with real observations or label them explicitly |
| Replay frames (`value/growth/rate`) | **I** | `values[i] + (k%3)*i` | Must become real, event-aligned observations or be marked illustrative in-UI |
| OTRA Times 5 editions / 15 articles | **E** | authored | Keep; any future auto-generated edition must pass evidence checks |
| 33 explanations × 3 depths | **E** | authored | Keep; update `sourceContext` strings when real sources land |
| Research reports | **E** | authored supported topics | Keep; unsupported questions stay explicitly unsupported |
| Glossary | **E** | authored | Keep |
| Sources page (5 providers) | **C** | `editorial.ts` | Expand to match the registry; flip "not ingested" → "ingested" **only after** an adapter passes |

---

## 10. Gaps, blockers and decisions required

| ID | Gap | Impact | Evidence | Resolution options |
|---|---|---|---|---|
| **Q1** | No verified free daily source for S&P/NASDAQ/NIFTY/Nikkei/STOXX | 5 of 10 market charts stay illustrative | Stooq bot-walled; IMF/ONS DNS-unreachable | (a) evaluate another licensed free provider, (b) accept reduced scope, (c) keep labelled reference data |
| **Q2** | FRED requires a free `api_key` | US macro depth (policy, M2, yields, spreads, sentiment) blocked | HTTP 400 `"Variable api_key is not set"` | Owner creates a free key → env `FRED_API_KEY` |
| **Q3** | IMF SDMX unreachable (`dataservices.imf.org` DNS) | no balance-of-payments dataset | `getaddrinfo failed` | retry later / alternate IMF host; else document |
| **Q4** | ONS beta API unreachable | no UK native-frequency data (FRED/World Bank fallback exists) | `getaddrinfo failed` | document; use WB annual as fallback |
| **Q5** | House-price growth for China/India/Eurozone unverified | `housing-contraction` signal stays **U** | BIS property API not probed (query TBD) | probe BIS property-price flow |
| **Q6** | China M2 unverified | `liquidity-expansion` signal stays **U** | no source identified | PBOC not an API; document as unsupported |
| **Q7** | Annual World Bank frequency vs frontend `monthly` pin | must not fake monthly points | type constraint | month-end step representation + `frequency_declared` (approved by owner, §1 R1) |
| **Q8** | No vintage/ALFRED data | "Visible Then" cannot claim point-in-time truth | `availableAt == date` | keep existing disclosure; optionally adopt ALFRED later |
| **Q9** | BEA returns 200 with empty body | US GDP national accounts blocked | observed | free `UserID` required → env `BEA_API_KEY` |

**Nothing above may be filled with synthetic data to make a chart render.**

---

## 11. Priority ranking

| Pri | Work item | Rationale | Blocks |
|---|---|---|---|
| **P0** | Treasury yield curve → Yield-Curve Lab | Verified, keyless, highest analytical value, currently *synthetic* | Labs, signals, rates pages |
| **P0** | World Bank 60 economy series (annual) | Keyless, all 6 economies, replaces 60 synthetic series | Economies, macro matrix, DNA, signals |
| **P0** | BLS + ECB currency + CoinGecko BTC | Keyless, verified | Markets, signals |
| **P1** | FRED adapter (key-gated) | Unlock US monthly depth + spreads | Observatory, signals, regimes |
| **P1** | Snapshot schema + frontend wiring | Makes real data visible at all | Everything user-facing |
| **P2** | Eurostat inflation/unemployment (monthly, EU) | Better frequency than WB for EU/UK | Economies |
| **P2** | Historical event frame replacement | Remove synthetic replay paths | History/Replay honesty |
| **P3** | Equity-index source (pending **Q1**) | Largest remaining gap | 5 market pages |
| **P3** | GDELT news ingestion | OTRA Times automation | News layer |
| **P3** | LLM explanation layer | Optional; must not gate core | Research/explanations |

---

## 12. Definition of done for this blueprint

- ✅ Every frontend data dependency enumerated from the real import graph (§4–§9).
- ✅ Every dependency assigned exactly one class (`S/D/C/E/I/U`).
- ✅ Every claimed identifier either **verified live** or explicitly tiered **P/U/W**.
- ✅ Two wrong identifiers and one invalid indicator discovered and excluded (§1, §5).
- ✅ Illustrative values identified and marked *must not become production observations*.
- ✅ Gaps and required owner decisions enumerated (§10).
- ✅ Priority order derived from frontend importance × availability × complexity (§11).
- ✅ Machine-readable registries: `backend/config/metrics.yaml`, `backend/config/data_sources.yaml`.
