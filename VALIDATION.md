# Verification record

All results below were produced by running the command in this working tree on
2026-10-30. Nothing here is inferred from file existence.

## Gates

| Gate | Command | Result |
|---|---|---|
| Backend tests | `pytest` (in `backend/`) | **401 passed** |
| Frontend tests | `npm test` | **59 passed** |
| Type checking | `npm run typecheck` | 0 errors, 0 warnings (1 non-blocking ESLint config hint) |
| Linting | `npm run lint` | clean |
| Production build | `npm run build` | **107 pages** |
| Snapshot generation (live) | `otra-pipeline --log-level INFO run` | 41 jobs, **10,787 observations**, 52 series, 0 failures, exit 0 |
| Snapshot integrity | `otra-pipeline verify` | verified (SHA-256 manifest) |
| Future-dated observations | every published point's `date` checked against the run date | **0 found** |
| CSP hash coverage | SHA-256 of each inline script present in the policy | **3/3 inline scripts hashed** |
| CSP page coverage | every `dist/**/*.html` inspected | **107/107 pages** |
| Python audit | `pip-audit` | no known vulnerabilities (local package not on PyPI, skipped) |
| Node audit | `npm audit --omit=dev` | 3 low (build-time `deepmerge`, accepted) |
| Workflow parsing | `yaml.safe_load` + step assertion | parses; global flag precedes the subcommand |
| Secrets in `dist/`, snapshots, logs | key/token pattern scan | none found |

`npm audit` exits non-zero because of the three accepted low advisories; the
audit report is the result, not a passing gate. No high or critical advisory is
present.

## What the live run actually published

Keyless sources only (no FRED key in this environment): US Treasury daily par
yields, World Bank annual indicators for six economies, BLS unemployment, ECB
reference rates, Eurostat EA20 HICP, CoinGecko Bitcoin.

The Treasury endpoint timed out on its first attempt during this run and
succeeded on retry; the other providers answered normally. Every one of the 52
published series carries at least one observation, 593 monthly points in total.
An unfinished calendar month is withheld: an observation is only published once
its month-end anchor has actually occurred, so no point is dated in the future.

Consequences visible in the product:

- Yield Curve Lab: observed curve for the most recent published date with at
  least three tenors (2026-10-29, 10Y–2Y +0.37 pp, 10Y–3M +0.80 pp, upward
  sloping), alongside the explicitly illustrative constructed curve.
- Signals computed from real observations where inputs are sourced:
  `labour-softening` Active, `inflation-persistence` Active,
  `external-deficit` Active, `disinflation` Watch. `restrictive-rates` is
  `Unavailable` without a FRED policy rate; `credit-expansion`,
  `housing-contraction` and `liquidity-expansion` are `Unavailable` because
  their inputs are not ingested (credit is stored as a level, not a growth
  rate, and is deliberately not mapped).
- Markets: Bitcoin and US 10-year Treasury read published observations; the
  five equity indices, gold, WTI and DXY remain explicitly illustrative
  (gold/WTI/DXY become sourced only when a FRED key is configured).
- Economies: growth, inflation and unemployment for the US, UK, Japan, China and
  India, plus Eurozone HICP, read published observations. Everything else stays
  illustrative and is labelled as such.
- Sources page lists every published series with provider, native frequency,
  latest period, unit and observation count, and states that the remaining
  series are illustrative.

## Not verified

- FRED, BEA and GDELT adapters were not exercised against live data: no keys are
  present. The FRED adapter is fixture-tested; BEA and GDELT have no adapter.
- The GitHub Actions workflow was parsed and its commands checked locally but
  not executed on GitHub (no push was made).
- Deployment was not performed; no hosting credentials were used.
- Response headers were not observed on a live host; only the in-document CSP is
  verifiable from the static build. `frame-ancestors` is ignored in a meta CSP,
  so `X-Frame-Options` depends on the host.
- No release vintages exist, so "Visible Then" is a disclosure-bounded
  approximation rather than point-in-time truth.
