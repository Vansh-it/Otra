# OTRA — Global Financial Intelligence

A complete, responsive financial research frontend built with Astro, Svelte, TypeScript, and Highcharts. The design uses an editorial grid, warm paper surfaces, burgundy and ink accents, local serif and sans-serif fonts, and functional analytical graphics.

## Run locally

Requires Node.js 22 or newer.

```sh
npm ci
npm run dev
```

The development server uses port 4173. `npm run build` creates a static site in `dist/`; `npm run preview` serves that production build.

## Product surfaces

- Observatory with market, macro, signal, and historical context.
- Ten market dossiers with stock charts, returns, volatility, drawdowns, and distributions.
- Six economy dossiers with ten-dimensional Country DNA and macro trends.
- Chronoscape with world geography, event filters, timeline, causal transmission, and an accessible event index.
- Thirteen historical dossiers and six interactive crisis replays.
- OTRA Times with five editions, edition sections, and fifteen authored articles.
- Five comparison modes, eight signal conditions and detail pages.
- Six functional Labs: correlation, condition scanning, drawdowns, yield curves, regimes, and macro relationships.
- Structured deterministic research reports, global search, shared Time Machine date context, sources, and methodology.
- A responsive product index at `/showcase`.

## Data contract

The numerical dataset is **deterministic and illustrative**, frozen to 30 June 2025. It is not a live market feed, an investment recommendation, or a record of actual historical releases. Reference market and macro observations begin in 2015. Historical event paths are separately labeled explanatory reconstructions. External sources are narrative and methodological references; their data are not ingested.

Time Machine stores its date and perspective in `t` and `mode` URL parameters. Visible Then excludes future observations and retrospective prose. Actual release vintages are unavailable; the interface discloses this limitation. Known Later permits retrospective historical explanation while current market and macro calculations retain the selected observation cutoff.

All tools calculate from shared data in `src/data/` through `src/calculations/` and `src/services/`. There is no backend, authentication implementation, LLM API, payment flow, or live data integration required to run the frontend. Research matches authored supported topics and reports unsupported requests explicitly. The optional WebMCP research action uses the same visible workflow.

## Engineering

Astro renders each route as static HTML. Svelte hydrates interactive islands, with below-the-fold charts deferred where practical. Highcharts modules and map topology load only where used. Fonts and geography are bundled locally. Tables have scroll containers, charts have textual summaries, native dialogs support keyboard focus, and a mobile menu exposes the full navigation.

```sh
npm run typecheck
npm run lint
npm test
npm run build
```

Unit tests cover calculation boundaries, observation availability, date context, replay bounds, data coverage, source relationships, and canonical signal derivation. `/showcase` provides seven viewport widths for inspecting all flagship surfaces.

Highcharts and Highcharts Maps are third-party dependencies; their applicable license terms govern their use. Other dependencies retain their respective licenses.

## Deployment

The project is configured as a static Sites application. Deploy the built `dist/` directory through the existing project configuration. Other static hosts can also serve the same output; configure their not-found handling to use `404.html`.
