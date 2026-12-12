# OTRA Times — Newspaper Transformation Final Report

**Date:** 2026-11-17  
**Final audit:** 2026-11-20  
**Branch / HEAD:** `main` / working tree intentionally uncommitted  
**Release decision:** **READY WITH DISCLOSED LIMITATIONS**

This sprint transformed OTRA Times into a polished international financial newspaper while preserving the existing OTRA architecture, branding, data, editions, Explain This and the historical archive. The live edition remains separate from the 1900–present historical archive. No commit, push, deployment, purchase or external publication was performed.

---

## A. Scope and guardrails

### Delivered
- A masthead with issue number, publication time, last successful refresh, edition age, story/source counts and a permanent-edition link.
- A functional 15-desk newspaper navigation that resolves against the live edition on desktop, laptop, tablet and mobile.
- A top-stories strip, lead story, secondary stories, Inside the Paper, Data Desk, section pages, article pages and historical archive images.
- Wikimedia Commons as the only image provider, with licence filtering, attribution, captions, alt text and standardized editorial aspect ratios.
- A central image service with deterministic queries, candidate ranking, cache, manual overrides, edition enrichment and historical enrichment.
- Responsive layouts for 1440, 1024, 768 and 390 px with no desktop gate hiding Times content.
- Frontend data-contract tests for desks and image attribution.

### Guardrails observed
- No destructive Git operation, reset, clean or destructive checkout.
- No paid image API, stock provider, scraping or AI-generated photograph.
- No commit, push, deployment, purchase or external publication.
- Environment files were not printed or reused.
- Historical values remain dated observations or explicitly labelled retrospective reconstructions.

---

## B. Wikimedia Commons image system

### Implementation
`backend/src/otra_news/images.py` is the single image service. It queries the Commons API with a project User-Agent, ranks candidates, rejects unsafe licences and subjects, caches results, enriches the current edition and enriches historical events. CLI commands:
- `otra-news images`
- `otra-news image-override --key ... --action remove|select|illustrative`
- `otra-news history --no-images`

The refresh workflow calls `ImageService.enrich_edition` before publication.

### Selection rules
- Institution/entity matching is required. A named institution in the headline must also appear in the candidate metadata before selection.
- Topic-only or region-only matches are rejected.
- Non-commercial, no-derivative, fair-use, copyright and unspecified licences are rejected.
- Logos, maps, diagrams, charts, screenshots, drawings, banners, document pages, bulletins and similar non-documentary files are rejected.
- Modern photographs are preferred for current stories; obvious historical cues are rejected for current stories.
- Manual overrides can remove, select or mark an image illustrative. Overrides survive refreshes.

### Current image coverage
- Current live edition: **10 images for 36 stories**.
- Historical archive: **4 images for 36 event dossiers**.
- 0 retrieval errors in the current image run.
- Where confidence is insufficient, no image is shown rather than an unrelated or misleading one.
- Four editorial overrides removed ambiguous Federal Reserve images and one historical Bank of England image; one override selected a modern Bank of England photograph.

### Attribution and host handling
- Every image carries provider, title, description, URL, thumbnail URL, width, height, MIME type, alt text, caption, credit, licence, licence URL and Commons source URL.
- Frontend image rendering is restricted to `upload.wikimedia.org` and `thumb.wikimedia.org`.
- CSP `img-src` allows both Wikimedia hosts.
- Wikimedia thumbnails are used at the API-requested width; arbitrary width variants are not generated because they can return 400 responses.
- If a Commons file is later deleted, a global capture-phase error handler hides the figure instead of showing a broken image.

---

## C. Newspaper experience

### Masthead and navigation
- Prominent “The OTRA Times” masthead with strapline, issue number, publication time, last successful refresh, story/word counts and permanent edition link.
- `Global edition · automated newsroom`, coverage date, feed status and edition age.
- 15 navigable desks: Front Page, Global Brief, World Markets, Central Banks, Global Economy, Banking & Finance, Corporate World, Asia & Emerging Markets, Europe & the Americas, Middle East & Africa, Energy & Commodities, Technology & Finance, Trade & Geopolitics, Data Desk and Historical Archive.
- All desks have live content.
- Navigation wraps responsively and remains fully usable at 1024, 768 and 390 px.

### Front page
- Top-stories strip with photographs and concise summaries.
- Lead story with headline, deck, byline, image, caption, credit, licence and chart.
- Inside the Paper section index.
- Also on the Front briefs.
- More front-page reports.
- Editor’s briefing.
- Section-by-section story grids.
- Data Desk table on desktop, with labelled stacked records at 820 px and below.
- Closing view.
- Provenance and limitations.

### Article and archive pages
- Article pages show breadcrumbs, section, region, confidence, headline, deck, byline, image, chart, publisher summary, source links and Explain This.
- Section pages filter the live edition into real desks.
- Data Desk page shows dated observations.
- Historical event and year pages can show a verified Wikimedia image with full attribution.

### Responsive verification
Chrome/CDP captures were taken at:
- 1440 × 2600 px
- 1024 × 2400 px
- 768 × 2600 px
- 390 × 3000 px

Results:
- No horizontal page overflow.
- No desktop gate on Times content.
- No broken image requests.
- All 15 desks reachable.
- Data Desk observations remain fully readable at 768 and 390 px as labelled stacked records rather than clipped columns.
- Top-story decks render once; no duplicate summaries.

---

## D. Verification performed

### Backend
- `525 passed, 1 warning`
- Includes image service tests for Commons API, licence rejection, ranking, cache, overrides and enrichment.
- Backend image runs: 10 current images, 4 historical images, 0 retrieval errors.

### Frontend
| Check | Result |
|---|---|
| `npm test` | **80 passed, 0 failed** |
| `npm run typecheck` | **0 errors, 0 warnings** (1 pre-existing Astro hint) |
| `npm run lint` | **0 errors, 0 warnings** |
| `npm run build` | **321 pages built** |
| `npm run data:sync` | verified snapshot digest and copied Times files |

### Browser verification
- Desktop, laptop, tablet and mobile captures were inspected.
- Article, section, Data Desk and historical pages were built and reached at desktop, tablet and mobile widths.
- Data Desk, Central Banks and archive pages were visually rechecked after the responsive fixes.
- No blank image containers, stretched images or enormous empty spaces were accepted.

### Final project audit (2026-11-20)
The whole project was re-audited and the confirmed defects were fixed:
- Data Desk tables stack into labelled records below 820 px instead of clipping at 768 and 390 px.
- Top-story deck text renders once in `StoryCard.astro`.
- The archive GDP chart only renders when the selected year is inside the series range.
- Every built HTML page has exactly one `h1`; the home page and all 12 Times section pages no longer duplicate it.
- The snapshot is split into summary, metadata and a 29-series interactive file. The full 2 MB snapshot no longer ships to every page.
- The global search index is fetched only when search opens, with loading and retry states instead of being serialized into every page.
- Chronoscape's date controls and copy derive from its actual 13-event 1929–2023 dataset.
- The archive's “Open current year” link uses the dataset's latest year rather than build time.
- Search now includes the 23 archive-only event dossiers plus the archive landing page: **129 valid entries**, up from 105.
- The ignored `frame-ancestors` directive was removed from the `<meta>` CSP, eliminating a browser console error on every page; clickjacking remains controlled by `X-Frame-Options: DENY` in the host headers.

Final results:
- `npm run build`: **321 pages**, exit 0.
- `npm test`: **80 passed**, 0 failed.
- Backend: **525 passed**, 1 warning.
- `npm run typecheck`: 0 errors, 0 warnings; `npm run lint`: clean.
- Browser route sweep: **34 routes × 6 desktop widths**, no overflow or console/page errors.
- Deep interactions **10/10**, hydration **41/41**, responsive gate **4/4**.
- Static crawl: 321 pages, 11,506 internal references, 389 distinct targets, **0 missing**, **0 duplicate-ID pages**, **0 heading problems**, 129 valid search entries.
- Homepage is **42,613 B / 13,942 B gzip**; the full snapshot is absent from page HTML and client chunks.

---

## E. Limitations and disclosures

1. **Image coverage is conservative.** 10 of 36 current stories and 4 of 36 historical dossiers have images. The paper intentionally shows no photograph where confidence is insufficient.
2. **Some repeated institutional photographs remain.** Federal Reserve stories use different construction photographs of the same building because that is the available documentary material.
3. **The published snapshot is dated.** It was generated at `2026-11-03T09:06:09Z`. The UI and Brain disclose this.
4. **One news feed is failing.** `cbc-business` returned a transport error; the edition was built from the other 23 feeds without inventing replacement coverage.
5. **Early archive years are not annual data.** 1900–1947 rely on curated chronology and dossiers; annual observations start in 1948. These are labelled, not padded.
6. **Automated edition copy is assembly, not original reporting.** There are 36 event dossiers; not every archive year has one.
7. **AI availability depends on external providers.** A provider timeout can produce the reference explanation with an explicit notice.
8. **The scheduled workflow is configured, not active.** It cannot be activated or verified without authorisation to commit, push and configure GitHub variables.
9. **No deployment was performed.** Local production build and local browser checks passed; hosting, proxy and CDN behaviour remain unverified.
10. **No commit, push or CI run.** The working tree is intentionally uncommitted.
11. **Prettier is not a CI gate.** The repository stores CRLF files, so `npx prettier --check` reports line-ending differences across existing files. The enforced checks are lint, typecheck, tests and build, all of which pass.

---

## F. Release verdict

**READY WITH DISCLOSED LIMITATIONS**

The newspaper transformation is implemented and verified locally: 525 backend tests, 80 frontend tests, typecheck, lint, a 321-page production build, a 34-route × 6-width browser sweep, 10/10 deep interactions, 41/41 hydration checks, 4/4 responsive gates, and a 321-page static crawl with no missing links, duplicate IDs or heading problems. The remaining limitations are conservative image coverage, a dated snapshot, one failing feed, intentionally non-annual early archive years, an unactivated scheduler, and unverified hosted behaviour. These are material but disclosed, bounded, and do not fabricate coverage.