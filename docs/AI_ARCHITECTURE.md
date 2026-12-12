# OTRA AI Runtime

A small, independent backend service lives beside the ingestion CLI at
`backend/src/otra_ai/`. It does **not** replace or enlarge the data pipeline —
the pipeline (`otra-pipeline`) remains purely scheduled and has no HTTP service.

## Why a separate package

OTRA is a static site backed by a scheduled ingestion pipeline. Once the
snapshot is published, readers need three new things that the pipeline cannot
provide:

- a **snapshot-grounded explanation** of any published series, tuned to an
  audience,
- a **chat** surface that stays on the published evidence (no open-ended web
  search, no world knowledge),
- optional **text-to-speech** narration with a browser fallback.

Adding those needs an API, streaming, rate limits, provider failover and a
cache. Mixing that into the pipeline would couple ingestion latency, scheduling
and error handling to visitors' expectations. So the AI pieces are a separate
Python package with its own settings, tests and lifecycle.

## What the runtime exposes

All paths are under `/api/v1/ai/`. There is no admin surface, no chat storage,
no user accounts and no plugin install point.

- `GET /healthz` — HTTP-layer liveness. Always returns 200 even with no
  providers configured.
- `GET /readyz` — operational readiness. Returns `200` only when the snapshot
  is loaded, the feature is enabled **and** at least one provider is
  configured. Otherwise it is `503` with `"status":"degraded"`, a
  `providers_configured` count and a `reason`
  (`no_provider_configured`, `snapshot_unavailable` or `ai_disabled`).
  `/healthz` stays the pure liveness check and still returns `200`.
- `GET /api/v1/ai/status` — a single lightweight JSON blob with AI enabled /
  kill switch, `providers_configured`, `chat_ready`, snapshot availability, TTS
  state, and one entry per provider slot with its label, model id, whether it
  is configured and whether its circuit is currently available. No key, header
  or credential is ever included. This is the status chip behind the research
  chat: with zero configured providers the chip says so instead of claiming the
  assistant is online.
- `POST /api/v1/ai/explain` — ask for a section explanation of a published
  series for a given audience. Returns the canonical section set plus provenance.
- `POST /api/v1/ai/chat` — SSE stream of an assistant turn. Events are
  `meta`, `delta`, `reset`, `done` and `error`.
- `POST /api/v1/ai/speech` — an audio/synthesis endpoint, or an honest `503`
  when TTS is not configured (the browser then falls back to the platform TTS
  voice).

## How explain and chat stay grounded

The browser never sends raw text, prices, chart values or full series data to
the AI service. It sends only:

- a **path** on the site (`route`), plus an **id**, a **section name**, an
  **audience** string and a short **series** list.

The AI runtime assembles the real evidence itself from the published snapshot and
manifest:

1. It picks series from the validated snapshot (`backend/snapshots/snapshot.json`
   plus `manifest.json`) in this order: the requested ids (validated against the
   snapshot), the route's mapped series (economy, market, signal), the signal
   record itself, and the yield curve for lab routes.
2. For a route with no mapped series — `/research`, `/`, a methodology page — it
   supplies a small **overview slice** of six published headline indicators and
   four published signals, with a note telling the model these are the dated
   overview, not figures printed on that page. If even those are absent, the
   context says no numbers are available and the model must not state any.
3. It deduplicates and assembles the window directly from snapshot values:
   latest and previous observed points, unit, frequency, observation count,
   sources and status. Unavailable series keep `latest: null`; they are never
   coerced to zero.
4. It stamps the window with the snapshot `generated_at`, `series_count` and a
   digest of the published data. The digest is part of the explain cache key.

If the snapshot cannot be read (file missing/corrupt/unavailable), the endpoint
returns a clear `503` **before** calling any provider. A bogus or count-mismatched
snapshot is treated as unavailable. Nothing is hallucinated from a bad snapshot.

### Numeric integrity

For explain (the only endpoint that must avoid fabrication), the runtime parses
the provider's JSON, drops the client tokens it does not trust (`section`,
`explanation_id`), then checks every number in the response against the
validated context numbers (tokenized left-to-right). If a number appears in the
answer that has no basis in the validated context, the runtime rejects **this**
response and falls through to the next provider in the chain. Failures **never**
get merged into a partial answer, and they never get surfaced as partial text.

If **every** provider in the chain rejects an explanation on numeric grounds,
the backend returns a safe `503 ai_unavailable` and the frontend shows its
authored reference explanation (`LocalExplanationProvider`). The browser never
receives a partial or numeric-failed answer. A numeric failure is logged, never
invented, never shown as prose.

## Provider model: sequential, one-at-a-time

The runtime keeps a planning table which maps friendly slot names to concrete
OpenAI-compatible endpoints, keys and model families, plus a vendor hint and
cost/quality cheap hints. Two slots are resolved at startup:

- NVIDIA NIM slots: `NVIDIA_BASE_URL` + `NVIDIA_API_KEY` (one key shared by
  every slot) or a per-slot `NVIDIA_API_KEY_<slot>` override. Unset slots are
  simply unnamed. One NVIDIA key can call every catalog model, so activation
  needs a single credential.
- An OpenRouter slot: enabled only when **both** `OPENROUTER_API_KEY` and
  `OPENROUTER_MODEL` are set, with the base URL from `OPENROUTER_BASE_URL`.

A slot is "configured" if its key and its model id are both set. The runtime
makes no `/models` call at startup; readiness is a configuration fact, and the
provider is only contacted when a request needs it.

Execution is **purely sequential**: the chain is a list. The first configured
slot whose circuit is closed and that stays under the per-request timeout gets
the attempt. If it fails (network, timeout, auth, rate limit, 5xx, malformed or
empty output), the failure is classified, the slot is put on cooldown and the
next eligible slot is tried. There is no automatic per-slot retry: a retry
would only repeat the same latency and cost. A valid response **stops the
chain immediately** — no merging of partial responses from different providers.
Timeouts do not overlap; concurrent requests are handled separately, one after
the other, and neither sleeps the other.

The `Circuit` component per slot tracks recent failure rate and rejects the
slot while it is in cooldown, forcing the chain to skip it for the relevant
window even if its provider is currently up. If the active provider invalidates
the response mid-generation, the chain discards its partial and tries the next
configured slot.

## Explain chain vs chat chain vs professional chain

Three chains live in settings and are **configurable**:

- explain: the default chain for section explanations (audiences `teacher`,
  `student`, `professional`).
- chat: the default chain for conversational turns.
- professional: an optional chain for the professional depth.

Models used, in the shipped defaults:

- `nvidia/nemotron-3.5-bolt-e4b` — NVIDIA, label `nemotron_bolt`
- `openai/gpt-oss-20b` — OpenAI-compatible, label `gpt_oss`
- `mistralai/mistral-large-4-1t-a52b` — NVIDIA or OpenRouter, label `mistral_large`
- `stepfun-ai/step-5-preview` — NVIDIA or OpenRouter, label `step_preview`
- `meta/muse-glimmer-30b` — NVIDIA or OpenRouter, label `muse_glimmer`

OpenRouter slots are only considered when the OpenRouter key and a model id are
both set. The shipped defaults do **not** send the OpenRouter key to NVIDIA
endpoints.

Each request carries a `prompt_version` string; response caching and cache
invalidation are keyed by prompt version, so upgrading a prompt invalidates the
old cache automatically.

## Audiences and depth

The three familiar audiences are `Student`, `Teacher` and `Professional`, built
from three prompt templates. The runtime honours the requested audience from the
request body — it cannot silently promote or downgrade.

The frontend keeps the public labels on the depth selector and adds a mapping
from the internal depth ids (`simple`, `student`, `analyst`) to the audience
strings the API expects:

- `student` → `student`
- `simple` → `teacher`
- `analyst` → `professional`

So the visible "Teacher" depth maps to a "teacher" audience on the wire, and the
"Professional" depth maps to "professional".

## Chat on the research page

There was no chat interface in this project; the Spec says to add one to the
existing Research page, and that is what happens. The chat lives in
`src/components/research/ResearchChat.svelte`, mounted by `src/pages/research.astro`
above the existing workbench. It:

- uses the same `src/services/ai.ts` client as explanation,
- streams from `/api/v1/ai/chat` via the `text/event-stream` client in the same file,
- renders assistant prose with the small safe Markdown renderer in
  `src/services/markdown.ts`,
- anchors its context to the current page, so it reads from the same validated
  context the rest of the site uses; `/research` has no series of its own, so it
  receives the published overview slice,
- trims history to the server's input budget (newest turns win, the current
  question is always kept) instead of failing with a validation error after a
  few long answers,
- surfaces the server's safe error reason (`rate_limited`, `ai_disabled`,
  `ai_unavailable`, …) and treats a stream that closes without `done` as an
  incomplete answer, never as success,
- offers stop / retry / regenerate / copy / clear, and clears stale speech when
  the context shifts.

Explain responses are machine-checked against the numeric context before they
are returned. Chat is **prompt-grounded but not numerically validated**: the
answer streams token by token, so a retrospective numeric check could only
discard text the reader has already seen. The system prompt forbids inventing
figures and requires saying that OTRA does not publish a fact; that is a
behavioural guard, not a proof. Treat chat as interpretation of the cited
snapshot, and use Explain (which is validated) when an exact figure matters.

It does **not** browse the web and it cannot invent prices or sources the site
does not publish. Errors are surfaced as ordinary messages; no raw provider
errors or reasoning traces reach the page.

## TTS and the browser fallback

Narration is provider-neutral. The API endpoint `POST /api/v1/ai/speech` speaks
an OpenAI-compatible `/audio/speech` request when TTS is fully configured
(key + provider + base URL + model + voice id), and returns an honest `503` when
it is not. `src/services/speech.ts` calls that endpoint first; if it gets a
`503`, a non-audio response, or an error, it falls back to the platform
`SpeechSynthesis` voice so a reader can always listen locally.

Speech is optional from the start. The site never requires an audio API key to
render, and the frontend uses `navigator.clipboard` and platform speech only —
no provider key is ever shipped to the browser.

## Rate limits, spend limits and storage

The runtime keeps several lightweight limits, all configurable in settings:

- total runtime budget per request (so an infinite chain of failing providers
  cannot burn the host),
- per-request timeout passed to each provider,
- concurrency cap, session cap, per-IP cap (the connecting address; forwarding
  headers are not trusted), daily request cap, and daily token cap (shared
  across endpoints, accumulated from `prompt_tokens + completion_tokens` when
  providers report it, estimated for streams).

It does not store conversation history, user profiles or analytics. A request is
matched to a session id and an originating IP for limits only; neither is
persisted except for the in-memory daily counters that reset daily.

## Cache

Explanation responses are cached in-process against a key built from the request
context + the snapshot data digest + the audience + the chain + the prompt
version. The cache has a TTL and is in-memory for the single-instance local
service; this is not a distributed cache. Status, explain readiness and
provider availability are not cached in a way a reader could mistake stale
information for live — they refresh on each call.

## Error strategy

The runtime never fabricates answers, never merges partial provider output, and
never hallucinates from a missing snapshot. Failures are mapped to one of:

- "service unavailable" responses for a bad snapshot, disabled AI, or no TTS,
- "try the next provider" signals for transient provider errors, or
- honest client-facing messages routed back from the frontend's AI client.

There is no hidden reasoning exposed to the page, no raw model error text, no
provider names exposed as marketing, and the frontend never shows a
"generating slowly" or "streaming" experience that could mislead readers.

## Local development

- Install the backend deps: `pip install fastapi uvicorn pydantic-settings
  python-dotenv certifi`.
- Start the service: `cd backend && python -m otra_ai`.
- Run the suite: `cd backend && python -m pytest -q`.
- Check which configured models the provider actually offers:
  `cd backend && python -m otra_ai.probe` (catalog only, free) and
  `python -m otra_ai.probe --live` (one minimal completion per model). The
  probe prints model ids and statuses only, never a key.
- Activate a provider by adding one line to `backend/.env`:
  `NVIDIA_API_KEY=...`. The service starts with **no credentials and no .env**
  and stays up; with zero configured providers `/readyz` is `503 degraded`, chat
  and explain return `503 ai_unavailable`, and the UI says the service is
  running but no provider key is configured. Nothing is fabricated.

For the frontend to actually *use* the service you also need the runtime running
and the `PUBLIC_AI_API_URL` env set to match `AI_CORS_ORIGINS` — otherwise the
built site still works because Explain This falls back to its reference
explanations and the chat shows an honest "service unavailable" state.

## Production note

The service still believes it lives on this machine (its base URL defaults to
`http://127.0.0.1:8787`). Put it behind your own proxy on a real deploy. Do not
open the AI endpoints to the open internet without the rate limits, CORS
allowlist and the daily/spend budget configured.

## Wiring in this repository

- `src/services/ai.ts` — the public-facing client the site's Explain This and
  chat surfaces call. Content is explained once, flows through the explain/cache
  logic, and streams chat as an SSE client.
- `src/services/markdown.ts` — a small safe Markdown renderer for assistant
  prose that escapes HTML first and only emits simple formatting.
- `src/services/speech.ts` — an optional TTS path to the API, with a browser
  `SpeechSynthesis` fallback.
- `src/components/explain/SpeechControls.svelte` — the narration controls with
  API/browser states.
- `src/components/explain/ExplanationPanel.svelte` — the existing Explain This
  panel rewired to call the AI service first and fall back to the reference
  explanation on error.
- `src/components/explain/ExplanationDepthSelector.svelte` — the depth selector
  surface now shows `Student`, `Teacher`, `Professional`.
- `src/pages/research.astro` — now mounts `ResearchChat` above the existing
  `ResearchWorkbench`.
- `astro.config.mjs` — CSP `connect-src`/`media-src` now allowlist the AI
  origin so the browser can reach it without opening the network to anyone.

## Verification status

Verified live in this working tree, against NVIDIA NIM, with keys supplied by
the owner and stored only in the gitignored `backend/.env`. No key appears in
source, docs, logs, responses or the browser bundle.

- `python -m otra_ai.probe --live`: `nemotron_bolt`, `mistral_large` and
  `step_preview` return `ok`; `gpt_oss` returns no body within 120 s and
  `muse_glimmer` needs ~62 s for 64 tokens, past the request budget. The chains
  therefore lead with `nemotron_bolt` (0.55–0.68 s to first byte).
- live streamed chat on `/research`: 65–67 `delta`, no `error` event, 1.4–2.3 s,
  answering from the overview context and quoting `3.71725` % CPI and `3.88` %
  DFF exactly as published;
- live follow-up carrying three prior messages: 98 `delta`, no `error` event,
  four turns in the browser;
- live Explain for all three audiences: 6/6 valid outputs, `nemotron_bolt`,
  3.1–5.8 s, no fallback, distinct `AUDIENCE:` prompts;
- browser check against the dev server with the real service: status `AI service
  online`, no "not reachable" notice, streamed answer, follow-up, no console or
  page errors.

One prompt defect surfaced only under the live model and is fixed: the numeric
guard (correctly) rejected a base-100 index, a prior-year date and computed
differences that the model invented. `AUDIENCE_RULES` and rule 8 now forbid
calculation outright, and `PROMPT_VERSION` moved to `2026-11-09.1`. The guard
and `AI_STRICT_NUMBERS=true` were not weakened; 6/6 audience runs then passed.

Earlier in the same tree, the full request chain was also exercised with no
credential against a local OpenAI-compatible stub, which proved the code path
including sequential fallback but not provider entitlement. That history stays in
`VALIDATION.md`.

## What is not verified

- Cloud TTS. No provider, model or voice is configured, so the API returns
  `503 tts_unavailable` and the browser uses SpeechSynthesis. TTS needs
  `TTS_PROVIDER`, `TTS_API_KEY`, `TTS_BASE_URL`, `TTS_MODEL` and `TTS_VOICE_ID`.
- Comparative answer quality across the five models. `gpt_oss` did not respond
  at all in testing and `muse_glimmer` exceeded the budget, so neither is in any
  chain; their keys and model ids stay configured for a one-line re-enable.
- Sustained load. One browser run hit a transient upstream stall (two 35 s
  timeouts, then `ai_unavailable`); the re-run and three consecutive HTTP runs
  succeeded, so this is upstream latency rather than a defect in the path.
- Chat answers are prompt-grounded but not numerically machine-validated;
  Explain remains validated. See the note at the end of this document.

Smoke test commands, once keys are in `backend/.env`:

  ```bash
  cd backend && python -m otra_ai.probe --live
  cd backend && python -m otra_ai
  # in another terminal:
  curl -s http://127.0.0.1:8787/readyz
  curl -s http://127.0.0.1:8787/api/v1/ai/status | python -m json.tool
  curl -s -N -X POST http://127.0.0.1:8787/api/v1/ai/chat \
    -H 'Content-Type: application/json' \
    -H 'X-OTRA-Session: local-smoke-0001' \
    -d '{"messages":[{"role":"user","content":"What does the snapshot show?"}],"route":"/research"}'
  ```

With no provider key the status call must show `providers_configured: 0`,
`/readyz` must be `503` with `reason: no_provider_configured`, and chat must
stream an `error` event. That is the verified zero-credential behaviour, not a
failed test.

- The OpenAI SDK was deliberately avoided: the runtime uses `httpx` so tokens
  are never sent to a third-party client library. This matches the requirement
  that keys stay server-side and that we stay away from shipping extra SDK surface
  into the bundle.
