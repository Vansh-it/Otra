# OTRA Times live edition

The newspaper has two halves that are deliberately separate:

1. **The newsroom** (`backend/src/otra_news`) fetches permitted RSS/Atom feeds,
   validates and deduplicates them, ranks and clusters the reports, selects
   Wikimedia Commons photographs, builds an edition, and publishes it
   atomically under `backend/snapshots/times/`.
2. **The newspaper** (Astro, `src/pages/times`) is a static build of the latest
   validated edition plus the immutable archive.

`otra-news refresh` is the only writer of a current edition. It never modifies
an earlier edition and never publishes an edition that fails validation.

## Refresh cadence

| Layer | Cadence | Mechanism |
| --- | --- | --- |
| Source ingestion + edition | every 10–15 minutes | `otra-news daemon --interval 900` on a long-running host |
| Static site rebuild | daily or on demand | `.github/workflows/refresh.yml` |
| Browser revalidation | on load and every 5 minutes | `LiveEdition.astro` |
| Visitor-triggered refresh | at most once per 5 minutes | `POST /times/refresh` (disabled by default) |

GitHub Actions is not used for the 15-minute loop: the scheduled workflow
builds and uploads an artifact, and this repository does not hold deployment
credentials. A static host cannot execute the refresh itself.

## Live JSON service

```bash
cd backend
PYTHONPATH=src python -m otra_news serve --host 127.0.0.1 --port 8788
```

| Endpoint | Behaviour |
| --- | --- |
| `GET /times/live.json` | Newest validated edition. `ETag`, `304`, `Cache-Control: public, max-age=60, stale-while-revalidate=300`. A missing or invalid edition is `503`, never an empty `200`. |
| `GET /times/status.json` | Last refresh attempt and per-feed health. |
| `GET /readyz` | `200` when an edition is readable, `503` otherwise. |
| `POST /times/refresh` | Visits a serialised gate. Requires `TIMES_ALLOW_REFRESH=1` and `X-Refresh-Token` matching `TIMES_REFRESH_TOKEN`; otherwise `403`/`401`. |

CORS is closed unless `TIMES_ALLOWED_ORIGINS` lists exact origins (comma
separated). No wildcard.

## What is genuinely live

- The backend edition **is** live: it changes only when new verified stories
  are published, never by shuffling old ones.
- The open front page revalidates against `/times/live.json` on load and every
  five minutes, and shows the edition's real timestamps and the result of the
  check. If the service is unreachable it says so; it does not show a fake
  "updated" state.
- A **static** page cannot replace its rendered stories without a rebuild or an
  SSR host. When the service reports a newer edition, the bar says so explicitly
  and the site must be rebuilt (`npm run build`) to publish it. There is no
  claim of in-place content updates on a static host.

To publish without a rebuild, serve the site through an SSR adapter (or a
reverse proxy that renders `latest.json`). That is a hosting decision, not a
code change this repository can make silently.

## Manual controls

```bash
cd backend
otra-news refresh                 # fetch, validate, build, publish
otra-news images                  # re-run Commons selection on the current edition
otra-news status                  # last attempt + last good edition
otra-news validate                # re-validate latest.json
otra-news report                  # audit counts
otra-news daemon --interval 900   # scheduled refresh loop
```

From the repository root, `npm run data:sync` verifies the published manifest
and copies the newspaper into the frontend build tree.
