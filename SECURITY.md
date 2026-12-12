# Security policy and architecture

**Scope:** the OTRA static site (`src/`, Astro/Svelte), the Python data backend
(`backend/`), the generated snapshots, and the refresh workflow.

Last reviewed: 2026-10-30. Every claim below was verified by the command noted in
§11; anything unverified is marked as such.

---

## 1. Threat model

OTRA's value is trustworthy evidence. The assets worth protecting are:

| Asset | Why it matters | Primary threat |
|---|---|---|
| Observation data and snapshots | Analysis is worthless if numbers are silently wrong | Tampering, truncation, mislabelled units/frequency |
| Source provenance | A claim without a source is not evidence | Fabricated or misattributed sources |
| Provider credentials (FRED, BEA, optional LLM) | Abuse, billing, quota theft | Leakage via code, logs, bundles, error messages |
| User trust in "real vs illustrative" | The product's core promise | Presenting synthetic values as observations |

Adversaries considered: an attacker who can modify files in transit or on the
hosting origin; a malicious or compromised upstream provider returning hostile
payloads; accidental credential commit; and a future contributor adding a
user-facing query surface without validation.

**Explicitly out of scope:** multi-tenant accounts, payments, and a live
database service — OTRA is a static site plus a batch pipeline. There are no
user accounts to protect and no write endpoints exposed.

## 2. Authentication and authorisation

The deployed product is a **static site with no API and no write endpoints**.
There is nothing to authenticate against, and no unauthenticated admin surface
exists.

The backend ships `backend/src/otra/security/auth.py` as a **tested
primitive** for a possible future service — nothing in the running product
calls it:

- `TokenValidator` — bearer-token validation with `hmac.compare_digest`
  (constant time); when no token is configured the endpoint is *disabled*
  rather than open.
- `generate_token()` — 32-byte URL-safe token generation, and
  `extract_bearer()` for the header.

`OTRA_ADMIN_TOKEN`, `Settings.admin_enabled`, the rate-limit settings
(`RATE_LIMIT_READ_RPM`, `RATE_LIMIT_ADMIN_RPM`) and the CORS settings
(`CORS_ORIGINS`) were **removed** in the November 2026 configuration cleanup.
OTRA runs as a static frontend plus a scheduled pipeline: there is no HTTP
service to authenticate, no rate-limit to enforce and no cross-origin surface
to allow-list, and keeping settings for a service that does not exist invites
someone to switch it on by accident. The only pacing in the product is
*outbound* — `HTTP_HOST_MIN_INTERVAL_SECONDS` spaces requests per provider
host.

**No HTTP service is implemented in this repository**, so no endpoint currently
authenticates or rate-limits. This is stated plainly rather than implied.

## 3. Input validation

Validation happens at four boundaries:

1. **Provider payloads** — every adapter validates structure and rejects
   malformed responses (wrong shape, unknown indicator, unparseable number,
   empty array). Provider strings are never interpolated into SQL: DuckDB writes
   use parameter binding, and table/column names are constants.
2. **Outbound URLs** — `security/urls.py` enforces HTTPS, rejects credentials
   in URLs, enumerates *every* DNS answer and rejects loopback/private/
   link-local/CGNAT/metadata ranges (SSRF defence), and can restrict hosts to a
   code-reviewed allowlist. `Fetcher` additionally caps response size, refuses
   redirects, spaces requests per provider host
   (`HTTP_HOST_MIN_INTERVAL_SECONDS`), and refuses bodies whose `Content-Type`
   is HTML, XHTML or any binary type **before** an adapter parses them — a
   provider that starts serving an error page cannot be mistaken for data.
   The DNS check runs at validation time and is not pinned into the socket;
   see §12 A8.
3. **Filesystem paths** — `security/paths.py:safe_join` confines reads/writes to
   a declared root and rejects `..`, absolute paths, drive letters, NUL bytes.
4. **Frontend snapshot** — `src/data/snapshot.ts` is the only module that reads
   published data. It rejects non-finite numbers, requires ISO dates, strips
   control characters and `<`/`>`, caps string lengths, and drops unknown fields.
   Astro and Svelte escape rendered text by default; no raw-HTML rendering is
   used for external data.

The registry (`backend/config/*.json`) is validated by Pydantic models with
`extra="forbid"`, duplicate-id checks, and status/evidence consistency rules, so
a metric cannot claim "verified" without a verified source tier.

## 4. Secret management

- Secrets are read **only** from the environment (`.env` locally, repository
  secrets in CI). No default value in `config.py` is a usable credential.
- `backend/.env.example` lists every variable with a placeholder and never a
  real key. `backend/.env` is gitignored, as are `*.pem`, `*.key`, `*.p12`,
  `*.jks`, `*.crt`, `*.cer`, `secrets/`, `*.secret`.
- `logging_setup.py` masks API keys, bearer/basic tokens and secret-looking
  query parameters before any record is written. `http.strip_secret_params`
  redacts credential parameters in every logged/raised URL.
- Errors raised to callers are pre-sanitised; raw provider bodies are never
  echoed.
- **Rotation:** keys are read at process start. To rotate without downtime,
  write the new value to the secret store, run one pipeline cycle to confirm,
  then remove the old value. Provider keys are independent of one another, so
  rotating one does not affect the others. There is no persisted copy to
  invalidate.
- **If a key leaks:** revoke it at the provider first, then redeploy with a new
  value; see §10.

## 5. Transport security

- All outbound requests go through `otra.http.Fetcher`, which builds an explicit
  TLS context from the `certifi` CA bundle and **cannot** be configured to skip
  verification (`allow_insecure_urls` exists only so tests can reach local
  fixtures and defaults to false; no production code sets it).
- Redirects are not followed, so a 302 cannot bypass the host policy.
- Registry entries declare `transport.scheme` as the literal `"https"` and
  `verify_tls` as `true`; a validator rejects anything else.
- Inbound TLS is the hosting provider's responsibility. `public/_headers`
  configures HSTS (`max-age=31536000; includeSubDomains`) and the other headers
  for hosts that honour it. If the deployment target ignores `_headers`, the
  equivalent must be applied at the reverse proxy — see §6.

## 6. Content Security Policy and security headers

The production build emits, in every page `<head>`, a policy generated by
Astro's `security.csp` option (`astro.config.mjs`). The `script-src` directive
contains `'self'` plus a **SHA-256 hash for each inline script Astro emits**, so
no `'unsafe-inline'` is required:

```
Content-Security-Policy: default-src 'self'; img-src 'self' data: blob: https:;
  font-src 'self' data:; connect-src 'self'; object-src 'none';
  base-uri 'self'; form-action 'self';
  worker-src 'self' blob:; script-src 'self' 'sha256-…' 'sha256-…' …;
  style-src 'self' 'unsafe-inline'
```

Rationale:

- `script-src 'self'` + hashes — no unhashed inline script can execute. Astro's
  hydration bootstrap is inline, so the hash list is generated per build by
  Astro rather than maintained by hand; a hand-written `script-src 'self'`
  without hashes would block every interactive island. The Time Machine boot
  script itself was moved to `/theme-boot.js`.
- **The host must not add a second CSP header.** A static policy cannot carry
  the per-build hashes, and two policies are enforced as an intersection, so a
  header CSP without them would disable hydration. `public/_headers` therefore
  carries no CSP; it sets the headers a `<meta>` tag cannot express.
- `style-src 'unsafe-inline'` — required by Highcharts, which sets element
  styles directly. Styles cannot execute script, so the residual risk is
  limited to CSS-based UI redressing; clickjacking is controlled by
  `X-Frame-Options: DENY` from `public/_headers` (or the proxy).
- `object-src 'none'`, `base-uri 'self'`, `form-action 'self'` — block plugin
  content, `<base>` hijacking and form exfiltration.
- `connect-src 'self'` — the site makes no runtime network calls. If a live API
  is added later, add that exact origin and nothing more.

Headers that cannot be expressed in a `<meta>` tag (`X-Content-Type-Options`,
`X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, HSTS) are in
`public/_headers` for static hosts that support it and must otherwise be set by
the reverse proxy:

```nginx
# Do NOT add a Content-Security-Policy here: the checksummed, per-build policy
# is inside each HTML document. Adding a static one would block hashed
# hydration scripts. Consider generating the header from the built HTML if a
# header-delivered policy is mandatory.
add_header X-Content-Type-Options "nosniff" always;
add_header X-Frame-Options "DENY" always;
add_header Referrer-Policy "strict-origin-when-cross-origin" always;
add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=()" always;
add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
```

**Known limitations:** the current static hosting configuration
(`.openai/hosting.json`) only declares a directory to upload. It does not apply
response headers. Until the host or proxy is configured, the `<meta>` CSP is the
only enforced policy; it cannot express `frame-ancestors`, so
`X-Frame-Options: DENY` must be set by the host. This is recorded as an accepted
risk (A1) in §12.

## 7. Dependency management

- Node versions are pinned by `package-lock.json`; Python ranges are pinned
  with upper bounds in `backend/pyproject.toml`.
- `npm audit --omit=dev` → **3 low** severity advisories (transitive `deepmerge`
  via `@astrojs/svelte`, build-time only, not in the browser bundle). Accepted:
  the fix requires a breaking downgrade of a core build integration.
- `pip-audit` → **no known vulnerabilities** (the local `otra-backend` package is
  skipped because it is not published to PyPI).
- CI runs both suites and the build on every refresh; `Dependabot` or a
  scheduled `pip-audit`/`npm audit` job is recommended but not enabled
  (repository settings, see §12).

## 8. Logging and monitoring

`logging_setup.py` emits one JSON object per line with timestamp, level, logger
and message. Security-relevant events logged: pipeline start/finish, per-source
fetch outcomes, adapter validation failures, snapshot publication and
verification, lock contention, and configuration presence (never values).

Never logged: API keys, bearer tokens, passwords, raw authorisation headers,
full provider URLs containing credentials, or full provider bodies.
`mask_secrets` is applied to every record, including exception text.

Retention: rotating file handler in `backend/logs/`; the directory is
gitignored. Logs contain no user data because there are no users.

## 9. Data integrity

- Every fetched payload is captured verbatim with a SHA-256 checksum before
  parsing; the checksum is stored on each observation (`raw_checksum`).
- The snapshot is written with temp-file + rename, then a SHA-256 manifest is
  written **last**, so a crash cannot leave a manifest claiming missing files.
- `otra-pipeline verify` and `npm run data:sync` both re-hash the snapshot and
  refuse to publish a mismatch. `data:sync` runs automatically via `prebuild`,
  so a tampered snapshot fails the build rather than reaching the site.
- Schema versions: observations (`SCHEMA_VERSION = 1`) and snapshots
  (`SCHEMA_VERSION = "1"`). A mismatch is an error, never a silent reinterpre-
  tation.
- A failed job never deletes or overwrites existing valid observations; the
  previous snapshot remains in place because publication is atomic.

## 10. Incident response

**Suspected secret leak**
1. Revoke the key at the provider (FRED / BEA / CoinGecko / LLM).
2. Remove it from the environment or secret store; if the leak exposed a machine
   or file holding several credentials, rotate every key stored alongside it.
   (There is no admin token in this product — `OTRA_ADMIN_TOKEN` was removed in
   the November 2026 configuration cleanup.)
3. Run `otra-pipeline run` to confirm every keyless source still works.
4. Grep the repository and `dist/` for the value and for key patterns; if it was
   committed, rewrite history only after the key is revoked (never before).
5. Record what was exposed and for how long.

**Suspected data tampering**
1. Run `otra-pipeline verify`. A mismatch means the snapshot changed after
   publication.
2. Do not rebuild the site from the tampered file. Delete the snapshot and
   re-run `otra-pipeline run` from the provider sources.
3. Compare raw captures (`backend/data/raw/`) checksums for the affected
   series.
4. If the tampering reached production, redeploy from a known-good commit.

**Suspected provider compromise or hostile payload**
1. Disable that job (remove it from the catalogue or unset its key).
2. Keep the last valid dataset: do not publish while the source is suspect.
3. Check adapters' schema guards: every adapter rejects unexpected shapes, so a
   hostile payload becomes a failed job, not corrupted data.

**Vulnerability disclosed in a dependency**
1. Check whether the vulnerable path is reachable (build-time vs runtime,
   browser vs server).
2. Apply the smallest safe upgrade; re-run tests, build, and both audits.
3. If no fix exists, document the exposure and mitigation in §12.

## 11. Security testing

`backend/tests/test_security.py` covers URL/SSRF rejection, path-traversal
rejection, secret masking, constant-time token comparison, hashing and manifest
tamper detection. `tests/snapshot.test.ts` covers frontend contract validation
and sanitisation.

Verified in this environment:

| Check | Command | Result |
|---|---|---|
| Backend tests | `pytest` (in `backend/`) | **459 passed** |
| Frontend tests | `npm test` | **72 passed** |
| Lint / types | `npm run lint`, `npm run typecheck` | clean, 0 errors |
| Production build | `npm run build` | 107 pages |
| Python audit | `pip-audit` | no known vulnerabilities |
| Node audit | `npm audit --omit=dev` | 3 low (accepted, §7) |
| CSP present in build | grep `dist/index.html` | present |
| Inline scripts vs CSP | SHA-256 of every inline script appears in the policy | 3/3 hashed |
| CSP coverage | every built page checked | 107/107 pages |
| Secrets in `dist/` | grep key patterns | none |
| Secrets in logs | grep key patterns | none |
| `.env` committed | `ls backend/.env` | absent (gitignored) |
| Snapshot integrity | `otra-pipeline verify` | verified |
| Content-type refusal | `test_http.py` content-type cases | HTML, XHTML and binary bodies refused; a missing header falls through to adapter validation |
| Outbound pacing | `test_http.py` pacing cases | per-host minimum interval enforced on every retry attempt |
| Log masking | `test_security.py::TestLogSinksAreMasked` | console message, console traceback and file sinks all masked; rotation bounds hold |
| Publish lock | `test_cli.py` lock cases | a standalone `publish` returns exit 3 while a run holds the lock |
| Backup / restore | `test_maintenance.py` (13 cases) | archives carry a SHA-256 per file and verify; zip-slip paths refused; restore renames the old copy aside instead of deleting |
| Disk preflight | `test_maintenance.py`, `test_cli.py` | a run below the free-space floor exits 4 before any network call |
| Secret scan | `node scripts/secret-scan.mjs` | clean; the 4 synthetic masking fixtures print as `[allowlisted]` and the allowlist is rule-scoped |

## 12. Known limitations and accepted risks

| # | Risk | Severity | Handling |
|---|---|---|---|
| A1 | Static host may not apply response headers; `<meta>` CSP is enforced but HSTS/X-Frame-Options are not, so clickjacking protection depends on the host | Medium | Configure host/reverse proxy; documented in §6 |
| A2 | `style-src 'unsafe-inline'` required by Highcharts | Low | No script execution path; revisit if Highcharts drops inline styles |
| A3 | 3 low npm advisories (build-time `deepmerge`) | Low | Accepted; fix requires breaking downgrade |
| A4 | No authentication because no API exists | Informational | Auth primitives + settings are ready if a service is added; never expose admin routes without them |
| A5 | No release vintages; `availableAt` equals the period (bounded conservatively at month-end) | Medium | Disclosed in the UI and methodology; Time Machine cannot claim point-in-time truth |
| A6 | BEA has no adapter; GDELT has no adapter | Low | Registry entries only, reported as unavailable rather than fabricated |
| A7 | A local `backend/.env` holds a live FRED key | Low | Ignored by Git, never logged (query credentials are redacted as `[REDACTED]`), never copied into snapshots or `dist/`. Rotate it if the machine or the file is exposed. GitHub Actions needs its own repository secret |
| A8 | Outbound DNS is validated before the request but not pinned into the socket, so a name whose answer changes between the check and the dial could still reach an internal address | Low | Fixed, code-reviewed provider allowlist; no request URL is influenced by user input; HTTPS only, redirects refused, response size capped, HTML/binary bodies refused. Reviewed 2026-11-03 — see `security/urls.py` |

## 13. Reporting a vulnerability

Report privately to the repository owner (do not open a public issue for an
unpatched vulnerability). Include the affected file or endpoint, reproduction
steps, and impact. Expect acknowledgement within 5 working days. Do not test
against production infrastructure you do not own.
