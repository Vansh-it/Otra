# Series-to-product coverage report

Generated as part of the November 3, 2026 completion sprint. It answers one
question honestly: **which published series actually reach a product surface,
and which do not.**

## Method

1. Take the published snapshot (`backend/snapshots/snapshot.json`, 60 series,
   8,360 observations).
2. Search every frontend source file (`src/**/*.{ts,astro,svelte}`, excluding
   the generated snapshot) for each series id.
3. Add the one indirection that a literal search cannot see: the fifteen
   `yc.us.*` tenor series are consumed by the backend's yield-curve payload
   (`snapshot.yieldCurve`), which the Yield Curve lab reads as a single object.
4. Classify the remainder.

A series with no frontend reference still appears on **Sources & data
provenance** (`/sources`), because that page is driven by the snapshot's
`freshness` array rather than by hand-written ids. "Not wired" therefore means
*not used to compute or draw anything*, not *invisible*.

| Result | Count |
| --- | ---: |
| Published series | 60 |
| Wired into a dossier, a market, a signal or the yield curve | 43 |
| Published but not used to compute or draw anything | 17 |
| Published observations | 8,360 |
| Signals with a published reading | 5 of 8 |

## Where each surface gets its data

### Economy dossiers (`src/data/economies.ts`, `LIVE_SERIES`)

| Dimension | Series | Notes |
| --- | --- | --- |
| Real GDP growth | `us.gdp_growth`, `gb.gdp_growth`, `jp.gdp_growth`, `cn.gdp_growth`, `in.gdp_growth` | World Bank annual, 65 points each (1961–2025) |
| Consumer inflation | `us.cpi_yoy` (monthly, 944 pts), `gb.inflation`, `jp.inflation`, `cn.inflation`, `in.inflation`, `ea20.hicp_inflation` | US uses monthly CPI YoY because it is the better measure of *current* inflation; the annual World Bank figure (`us.inflation`) stays published but is not the one drawn |
| Policy rate | `us.policy_rate` | Only the US has a published policy series; the other five dossiers keep their reference series |
| Unemployment | `us.unemployment` (142 pts), `gb.unemployment`, `jp.unemployment`, `cn.unemployment`, `in.unemployment` | US depth comes from the 10-year BLS window |
| Current account (`trade`) | `us.current_account`, `gb.current_account`, `jp.current_account`, `cn.current_account`, `in.current_account` | Wired this sprint: World Bank `% of GDP` matches the dimension label exactly |
| Fiscal balance (`fiscal`) | `us.fiscal_balance`, `gb.fiscal_balance`, `in.fiscal_balance` | Japan and China publish no general-government balance in this indicator set, so those two dossiers keep the reference series |
| Private credit growth (`credit`) | *none* | Published `*.credit_to_gdp` is a **level** (% of GDP), not a growth rate — see below |
| Money supply growth (`liquidity`) | *none* | Published `us.m2_level` is a **level** (USD billions) and is US-only — see below |
| House-price growth (`housing`) | *none* | No property-price series is ingested — see below |
| Currency index (`currency`) | *none* | `ea.usd_per_eur` is a bilateral **rate**, not an index — see below |

### Markets (`src/data/markets.ts`)

`mkt.wti` (490 pts), `mkt.dxy` (250), `mkt.us10y` (118), `crypto.bitcoin` (13).

### Yield curve

The fifteen `yc.us.*` tenor series (1m, 2m, 3m, 4m, 6m, 1_5m, 1y, 2y, 3y, 5y,
7y, 10y, 20y, 30y — 118 month-end points each from ten years of daily Treasury
par yields) are assembled by the backend into `snapshot.yieldCurve`, which the
Yield Curve lab and the markets page read.

### Signals (`backend/src/otra/derived.py` → `snapshot.signals`)

| Signal | Inputs | Published |
| --- | --- | --- |
| `restrictive-rates` | `us.policy_rate_monthly` − `us.cpi_yoy` | yes |
| `disinflation` | `ea20.hicp_inflation` | yes |
| `labour-softening` | `us.unemployment` | yes |
| `inflation-persistence` | `gb.inflation` | yes |
| `external-deficit` | `us.current_account` | yes |
| `credit-expansion` | credit growth (not ingested) | **Unavailable** |
| `housing-contraction` | property prices (not ingested) | **Unavailable** |
| `liquidity-expansion` | money supply growth (not ingested) | **Unavailable** |

## Published but not wired — and why

| Series | Reason it is not drawn |
| --- | --- |
| `de.gdp_growth`, `de.inflation`, `de.unemployment`, `de.current_account`, `de.fiscal_balance`, `de.credit_to_gdp` | Germany is not one of the six economy dossiers. The data is real and visible on `/sources`, but there is no German dossier page to host it, and inventing one would be new product surface rather than coverage. |
| `us.credit_to_gdp`, `gb.credit_to_gdp`, `jp.credit_to_gdp`, `cn.credit_to_gdp`, `in.credit_to_gdp`, `jp.fiscal_balance`, `cn.fiscal_balance` | Credit dimension is labelled "Private credit growth (% YoY)". These are **levels** in "% of GDP"; wiring them would plot a level under a growth-rate label. `cn.fiscal_balance` and `jp.fiscal_balance` currently publish zero observations (the provider returns no values) and are marked `unavailable`. |
| `us.inflation` | Superseded by `us.cpi_yoy` for the dossier; kept published for provenance. |
| `us.m2_level` | Level in USD billions, US-only. The liquidity dimension is labelled "% YoY" and the one liquidity signal is a China condition, so wiring it would mislabel units *and* answer the wrong question. |
| `us.policy_rate_monthly` | A derived input consumed by the pipeline's real-rate signal, not a product surface of its own. |
| `ea.usd_per_eur` | USD per EUR is a rate; the `currency` dimension is an index. Wiring it would mislabel units (see the deliberate-gap note below). |

## Depth by source (what this sprint changed)

| Source | Before | Now |
| --- | --- | --- |
| World Bank (36 jobs) | 1 observation per series (`mrnev=1`) | full 1960–2025 history in one page — up to 66 observations per series |
| BLS `LNS14000000` | 4-year window | 10-year window, the widest the keyless public API returns (117 observations) |
| Treasury yield curve | current calendar year only | one job per year for ten years (118 month-end points per tenor) |
| Eurostat HICP | newest 24 periods | newest 360 periods (301 monthly observations, 1996→) |
| CoinGecko BTC/USD | 365 days | unchanged by design — the documented API limit is honoured, not bypassed |

## Known gaps (documented, not silently dropped)

* **GBP/JPY/INR per-EUR reference rates** are supported by the existing ECB
  adapter but are not published: they are bilateral rates and there is no
  index-valued currency surface to put them on. Wiring raw rates under a
  "Currency index" label would mislabel units.
* **Eurostat HICP ends 2025-12.** Verified against the provider on
  2026-11-03: Eurostat's own dissemination reports
  `OBS_PERIOD_OVERALL_LATEST=2025-12` and `updated=2026-02-06` for both
  `prc_hicp_manr` and `prc_hicp_midx`. This is provider staleness, not an OTRA
  query bug; the query now requests thirty years of depth so the history is
  complete up to whatever the provider has published.

---

## Source investigation for the three Unavailable signals and the equity gap

Every probe below was run live on **2026-11-03**. No credential was printed at
any point; the FRED requests used the key already configured in `backend/.env`
and printed only the response metadata.

### Housing — source VERIFIED, integration is an owner action

| | |
| --- | --- |
| Endpoint | `https://stats.bis.org/api/v2/data/dataflow/BIS/WS_SPP/1.0?startPeriod=2025-Q1&format=csvdata` |
| Result | **HTTP 200**, `text/csv`, 52,633 bytes |
| Shape | `FREQ,REF_AREA,VALUE,UNIT_MEASURE,UNIT_MULT,...,TIME_PERIOD,OBS_VALUE,OBS_STATUS,...` — quarterly rows |
| Sample values | `2025-Q1 0.9041`, `2025-Q2 1.3481`, `2025-Q3 1.6532` (`REF_AREA=4T`) — percent change over 12 months |
| Licence | BIS Data Portal terms; attribution to *Bank for International Settlements* required |
| Why it fits | The `housing` dimension label is "House-price growth (% YoY)" and the series is already a YoY percent change — no unit translation |

**Not integrated in this sprint.** Doing it properly means a CSV adapter
mirroring `backend/src/otra/adapters/ecb.py`, six catalogue jobs (US, GB, JP,
CN, IN, euro area), a `housing` entry in the dimension-to-series mapping,
frontend `LIVE_SERIES` entries, adapter tests and a full
ingest → publish → `data:sync` → frontend-test cycle. Half of that would be
worse than none of it, so it is handed over as a single scoped item — see
`REMAINING_WORK_LOG.md`. Until then `housing-contraction` stays **Unavailable**,
which is the honest state: no observation, no reading.

### Credit — no growth-rate source located (honest negative)

* The ingested `*.credit_to_gdp` series are **levels** in "% of GDP"; the
  dimension is labelled "% YoY". They are deliberately not wired.
* BIS dataflow ids `CRE`, `CBS`, `QBS`, `WS_CBS`, `WS_TOT` were each probed at
  `https://stats.bis.org/api/v2/data/dataflow/BIS/<id>/1.0` → **HTTP 404** for
  every candidate, and the API refuses to list dataflows
  (`/dataflow/*` → HTTP 501 `dataflow resource not supported`), so the correct
  id could not be discovered programmatically inside this sprint.
* FRED `BAMLH0A0HYM2` (ICE BofA US High Yield effective yield) was verified
  available — HTTP 200, 2023-11-03 → 2026-10-30, 4.04 → 3.44 — but it is a
  **credit spread**, not credit growth. Publishing it under this dimension
  would be a mislabel, so it was not adopted.

Result: `credit-expansion` stays **Unavailable**. The recorded reason is now
"no verified credit-*growth* series located", not "no credit data exists".

### Liquidity — no growth series located

World Bank indicator probes for broad-money growth (`FM.LBL.MQMY.CN`,
`FM.LBL.MQMY.GN`, `FM.LBL.MQMY.ZG`, `FM.AST.PRVT.GD.ZG`) each returned
**HTTP 302** to an API error page, i.e. those ids do not resolve. The only
ingested money series is `us.m2_level` — a level, in USD billions, US-only —
while the dimension is labelled "% YoY" and the signal is a China condition.
Result: `liquidity-expansion` stays **Unavailable**.

### Equity — VERIFIED available from a source OTRA already ingests

| Series | FRED API metadata | Public CSV check |
| --- | --- | --- |
| `SP500` | "S&P 500", units `Index`, Daily, Close, last updated 2026-11-02 | `https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500` → **HTTP 200**, 2,608 rows, 2016-11-03 `2088.66` → 2026-10-30 `7580.07` |
| `NASDAQCOM` | "NASDAQ Composite", units `Index Feb 5, 1971=100`, Daily, Close, last updated 2026-11-02 | `?id=NASDAQCOM` → **HTTP 200**, last row 2026-11-02 `25164.36` |

No scraping and no licence workaround is involved: both come from FRED, the
same provider OTRA already calls for six other series. Integrating them costs
two FRED catalogue jobs plus two entries in the market registry
(`src/data/markets.ts` and its source registry) plus one ingest cycle — an
owner action, not a research problem. They are index **levels**, which suits the
market surface (it already publishes level series such as `mkt.us10y`); they
would not satisfy a "% YoY" dimension.

### Gold — unresolved, and deliberately not guessed

`GOLDPMGBD228NLBM`, `GOLDAMGBD228NLBM`, `MKTGOLD` and `XAUUSD` all returned
**HTTP 404** from this FRED instance. `IQ12260` returns HTTP 200 but its values
run `13.0` (1984-12-01) → `163.1` (2026-09-01), which is not a USD/troy-oz
price; the unit could not be established from the data alone. Publishing a
series whose unit is unknown is worse than publishing no series, so no gold
series is ingested. This gap stays open and visible.
