# Owner action checklist

Only items that genuinely need the repository owner. Everything that could be
done locally — code, tests, snapshot publication, documentation, CI files — is
already done in this working tree.

Nothing here has been started: no account was created, no subscription was
purchased, nothing was pushed, nothing was deployed.

## 1. Credentials (names only)

| Variable | Where | Needed for | If absent |
|---|---|---|---|
| `FRED_API_KEY` | GitHub Actions secret, and `backend/.env` locally | WTI, broad dollar index, effective fed funds, monthly fed funds, US CPI YoY, US M2 | Keyed jobs are skipped; previously published observations are retained |
| `BEA_API_KEY` | optional, `backend/.env` | Quarterly US GDP depth (no adapter yet) | US growth stays annual World Bank |

`BLS_API_KEY` and `COINGECKO_API_KEY` are optional: both providers currently
answer without a key at the depth OTRA uses.

## 2. Provider and licensing decisions

- **Equity indices** — S&P 500, Nasdaq-100, NIFTY 50, Nikkei 225, STOXX Europe
  600. Recorded as gap Q1 in `backend/config/metrics.json`; these five dossiers
  remain explicitly illustrative. **Decision needed:** FRED `SP500` and
  `NASDAQCOM` were verified reachable on 2026-11-03 (official series-API
  metadata plus `fredgraph.csv`, daily close through 2026-11-02 / 2026-10-30),
  so the S&P 500 dossier could move to sourced by adding one catalog job, one
  data-source entry and a market-registry change — approve that integration or
  keep the equity block illustrative. NASDAQ Composite is *not* the Nasdaq-100,
  so `/markets/nasdaq-100` still needs its own source, and NIFTY 50, Nikkei 225
  and STOXX Europe 600 have no verified free licensed source.
- **Gold** — a licensed feed is required before `/markets/gold` can move off
  illustrative data (gap Q2). Verified 2026-11-03: the LBMA fixing ids on FRED
  (`GOLDPMGBD228NLBM`, `GOLDAMGBD228NLBM`, `MKTGOLD`, `XAUUSD`) return HTTP 404
  from `fredgraph.csv`; `prices.lbma.org.uk/json/*.json` did not respond at all
  from this environment (25 s timeout); FRED `IQ12260` answers but its unit
  could not be established, so it was deliberately not ingested.
- **House prices** — source verified, integration not started (gap Q5). BIS
  dataflow `BIS:WS_SPP:1.0` answered HTTP 200 with quarterly YoY percent change
  on 2026-11-03. Integrating it means writing an SDMX-CSV adapter, per-country
  jobs, a housing dimension mapping and a full re-ingest; until then
  `housing-contraction` stays `Unavailable`.
- **Private credit growth, China M2** — the other two unavailable signals
  (`credit-expansion`, `liquidity-expansion`). No credit-*growth* series and no
  China M2 growth series were located, so publishing a level under a growth
  label would be a mislabel. Keep them unavailable until a real series is
  chosen (gaps Q6 and the credit row in
  `docs/implementation/SERIES_COVERAGE.md`).

## 3. Hosting and domain

- Choose a static host (any host that serves `dist/` and supports a 404 page).
- Decide the domain/DNS. None is configured.
- Apply the header policy from `public/_headers` on the host or reverse proxy;
  the per-page CSP meta tag must remain the only CSP.
- Inspect a real hosted response afterwards — headers are unverified until then.

## 4. GitHub

- Add the `FRED_API_KEY` repository secret (used only by `refresh.yml`'s
  ingestion step; `ci.yml` never references a secret).
- Push the repository. `.github/workflows/ci.yml`,
  `.github/dependabot.yml` and `.github/secret-scan-allow.txt` are new and
  untracked — they take effect only after the first push, and CI has never run.
- Confirm the Actions permissions stay `contents: read` for both workflows
  (they declare it in the YAML; the repository setting should not widen it).
- Manually trigger `refresh.yml` once and confirm the artifact uploads.
- Approve Dependabot PRs (config added at `.github/dependabot.yml`).

## 5. Deployment and acceptance

- Authorise the first deployment (nothing has been pushed or deployed).
- Visual/product acceptance. The browser checks that Playwright would cover are
  **already executed** in this working tree with four dependency-free CDP
  harnesses against `npm run preview`: route sweep (30 routes × 6 widths, no
  console errors), responsive gate (1024/1023/900/375), interaction suite, and
  `tests/hydration-check.mjs` (41/41 — the DOM shows the published readings).
  Playwright is not a dependency; approve installing it only if you want that
  coverage in CI as well.
- Nothing was pushed, so no pipeline refresh is outstanding: the snapshot in
  this tree was regenerated from live providers on 2026-11-03 (56/56 jobs, 0
  failures). Routine refreshes then follow the schedule in
  `.github/workflows/refresh.yml`.
