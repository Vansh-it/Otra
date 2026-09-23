# Frontend delivery notes

The delivered source is the existing OTRA project, completed in place. The earlier `OTRA-frontend-current-exact.zip` remains a separate, unchanged snapshot.

## Verified gates

- Production build: 107 generated HTML pages, including the not-found page.
- Type checking: zero errors and zero warnings in Astro and Svelte. Astro reports one non-blocking ESLint configuration deprecation hint.
- ESLint: passes.
- Unit tests: 32 passing calculation, data-contract, date-context, signal, and replay tests.
- Static output audit: 5,216 local links and asset references resolve.
- Browser checks: global search; Time Machine and cross-page date propagation; unavailable historical observations; replay stepping, playback, speed, layers and reset; geographic event filtering; comparison inputs; all six Labs; authored comparative research and unsupported-question handling.
- Responsive checks: Observatory and Markets measured at 1440, 1280, 1024, 768, 430, 390 and 360 pixel preview widths without horizontal page overflow. Representative editorial, history, comparison and research layouts were also reviewed at mobile size. Mobile navigation exposes all main sections.

## Development handoff

Run `npm ci`, then `npm run dev`. See `README.md` for the data contract, commands, architecture and deployment information. Run `npm run build` to recreate the production assets; generated output and installed dependencies are intentionally excluded from the source archive.

The frontend uses deterministic illustrative data with a 30 June 2025 reference date. It includes no live-feed or backend integration. Research uses authored local reports, and historical numeric replays are explanatory reconstructions. Those boundaries are disclosed in the interface and README.
