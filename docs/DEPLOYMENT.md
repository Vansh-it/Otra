# Deployment preparation

OTRA is a **static site plus an offline data pipeline**. There is no server
process to run: the Astro build reads the published snapshot at build time and
emits `dist/`, which any static host can serve.

Nothing in this document has been executed against a real host. No hosting
account exists, no domain is configured and nothing has been deployed. Claims
that depend on a live response are marked **unverified**.

---

## 1. Build

| Step | Command | Verified |
|---|---|---|
| Install | `npm ci` | yes |
| Build | `npm run build` | yes — **107 pages**, exit 0 |
| Output | `dist/` | yes |
| Local preview | `npm run preview` (port 4173) | yes |

`build` is preceded by `prebuild`, which runs `npm run data:sync`. That script
re-verifies the SHA-256 manifest of `backend/snapshots/snapshot.json` before
copying it to `src/data/generated/snapshot.json`, so a tampered or truncated
snapshot fails the build rather than shipping bad numbers.

Environment variables are **not required** for the frontend build. Provider
credentials are only read by the Python pipeline.

## 2. Snapshot publication

The site ships whatever snapshot is committed. To refresh it:

```sh
cd backend
../backend/.venv/Scripts/python.exe -m otra.cli publish   # no network
# or a full fetch + publish:
../backend/.venv/Scripts/python.exe -m otra.cli run
cd ..
npm run data:sync
npm run build
```

`publish` writes `snapshot.json` through a temp file and rename, then writes
`manifest.json` last, and re-verifies both. Publication is protected by the
pipeline lock, including the nested case where `run` publishes internally.

`npm run data:sync` verifies the manifest checksum. A host must never serve
`backend/`; only `dist/` is deployed.

## 3. Static assets and caching

- Hashed assets live under `dist/_astro/`; those are safe to cache
  immutably (`Cache-Control: public, max-age=31536000, immutable`).
- HTML must be short-lived (`no-cache` or a few minutes) because a new snapshot
  changes the rendered numbers.
- Fonts and the map collection are bundled locally, so there are no
  third-party asset origins to allow.
- `404.html` is generated; configure the host's not-found handling to serve it.

## 4. Security headers

`public/_headers` carries the intended policy:

```
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=()
Strict-Transport-Security: max-age=31536000; includeSubDomains
X-XSS-Protection: 0
```

**CSP is deliberately not in `_headers`.** Astro emits a per-page
`<meta http-equiv="content-security-policy">` containing SHA-256 hashes for its
inline hydration bootstrap. A second, static CSP header without those hashes
would block hydration. `frame-ancestors` is ignored inside a meta policy, which
is why `X-Frame-Options` remains the clickjacking control.

The `_headers` file is only honoured by hosts that support that convention
(Netlify-style). On nginx/Caddy the equivalent header block must be configured
at the server or reverse proxy; see `SECURITY.md` §6.

**Unverified:** no hosted response has been inspected. Header behaviour, HSTS
eligibility and CSP enforcement are unconfirmed until a real origin is checked.

## 5. Refresh workflow

`.github/workflows/refresh.yml` runs pipeline → verify → build → upload `dist/`
as an artifact. It does not deploy. `.github/workflows/ci.yml` is the push/PR
gate (secret scan, frontend lint/typecheck/tests/build/audit, backend tests,
snapshot verify, `doctor`, `pip-audit`). Both were validated locally only; the
CI gate has not executed on GitHub in this pass.

`FRED_API_KEY` must exist as a repository secret for the refresh workflow to
fetch FRED series. Without it the pipeline still runs and simply skips the
keyed jobs; the previously published observations are retained.

## 6. Rollback

1. `otra-pipeline backup` writes a verified zip of the store and snapshot with a
   per-file SHA-256 manifest (it holds the lock, so the copy cannot be torn).
2. `otra-pipeline restore <archive> --into <dir>` verifies and extracts to a
   scratch directory; `--apply` renames the existing copy to
   `*.pre-restore-<ts>` instead of deleting it.
3. For a pure hosting rollback, redeploy the previous `dist/` artifact or the
   previous commit and rebuild — no data migration is involved.

No production data is deleted automatically by any of these commands.

## 7. Pre-deploy checklist

- [ ] `npm ci && npm run build` succeeds from a clean checkout.
- [ ] `otra-pipeline verify` reports `snapshot verified`.
- [ ] `otra-pipeline doctor` passes all preflight checks.
- [ ] The host serves `404.html` for unknown paths.
- [ ] Hashed-asset and HTML cache policies are set as in §3.
- [ ] `_headers` is applied by the host, or mirrored in the reverse proxy.
- [ ] Exactly one CSP is in effect (the per-page meta tag), not two.
- [ ] A real hosted response is inspected before claiming headers are verified.
