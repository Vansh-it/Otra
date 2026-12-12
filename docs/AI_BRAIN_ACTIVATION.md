# AI Brain — activation runbook and one-go agent prompt

This file is both the runbook and a prompt you can hand to an agent. Everything
here was executed in this repository on 2026-11-09 and verified live against
NVIDIA NIM. Nothing in this file is a credential.

Architecture, endpoints and threat model: [`AI_ARCHITECTURE.md`](./AI_ARCHITECTURE.md).
Gate results: [`../VALIDATION.md`](../VALIDATION.md) section `2026-11-09 (c)`.

---

## Copy-paste prompt for an agent

> Activate and verify the OTRA AI Brain and the Research Chat in one pass.
>
> HARD RULES
> 1. Credentials exist only in the gitignored `backend/.env`. Never print,
>    echo, log, screenshot, commit or return a key. Never put one in `src/`,
>    `public/`, docs, tests, or any `PUBLIC_*` variable.
> 2. Do not commit, push, deploy, reset, clean or discard existing work.
> 3. Do not redesign the frontend and do not recreate features that exist.
> 4. Never fabricate provider IDs, model names, numbers or test results. If a
>    model is not usable, say so and take it out of the chain.
>
> STEPS
> 1. Inspect `backend/.env` for the presence of variables only (e.g.
>    `grep -oE '^[A-Z_]+' backend/.env`). Never print values. If a required key
>    is missing, stop and report exactly which variable is missing.
> 2. Ensure the AI block below is present and the chains list only models that
>    answer within budget.
> 3. Run `cd backend && PYTHONPATH=src python -m otra_ai.probe --live` and record
>    the per-slot `catalog`/`live` result. Remove any slot that times out from
>    `AI_CHAT_CHAIN`, `AI_EXPLAIN_CHAIN`, `AI_PROFESSIONAL_CHAIN`.
> 4. Start the service, then confirm `GET /readyz` is `200` with
>    `providers_configured >= 1` and `chat_ready: true`.
> 5. Send one real streamed chat request and confirm a `done` event and no
>    `error` event; check the answer quotes only snapshot figures.
> 6. Send one real Explain request per audience and confirm three `200`s with
>    distinct wording.
> 7. Open the Research page in a browser on the dev server and confirm the chat
>    says the service is online, a question streams an answer, and a follow-up
>    keeps history.
> 8. Run the regression gates and report exact output.
>
> ACCEPTANCE
> - `/readyz` ready, chat streams from a real provider, all three audiences
>   Explain live, browser chat works, `python -m pytest -o addopts=""` passes,
>   `npm test` / `npm run typecheck` / `npm run lint` / `npm run build` pass,
>   `node scripts/secret-scan.mjs` is clean, and no key appears in `git status`.
> - Report which model actually answered, with measured latency, and list
>   anything that could not be verified.

---

## 1. Environment block

Copy the pattern, keep real values only in `backend/.env`:

```dotenv
# Shared key fills any NVIDIA slot left empty; a slot-specific key wins.
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1
NVIDIA_API_KEY=<nvidia-key>
NVIDIA_API_KEY_NEMOTRON_BOLT=<nvidia-key>
NVIDIA_API_KEY_MISTRAL_LARGE=<nvidia-key>
NVIDIA_API_KEY_STEP_PREVIEW=<nvidia-key>
NVIDIA_API_KEY_GPT_OSS=<nvidia-key>
NVIDIA_API_KEY_MUSE_OSS=<nvidia-key>

NVIDIA_MODEL_NEMOTRON_BOLT=nvidia/nemotron-3.5-bolt-e4b
NVIDIA_MODEL_MISTRAL_LARGE=mistralai/mistral-large-4-1t-a52b
NVIDIA_MODEL_STEP_PREVIEW=stepfun-ai/step-5-preview
NVIDIA_MODEL_GPT_OSS=openai/gpt-oss-20b
NVIDIA_MODEL_MUSE_GLIMMER=meta/muse-glimmer-30b

AI_ENABLED=true
AI_KILL_SWITCH=false
AI_HOST=127.0.0.1
AI_PORT=8787
AI_CORS_ORIGINS=http://localhost:4173,http://127.0.0.1:4173
AI_REQUEST_TIMEOUT_SECONDS=35
AI_TOTAL_BUDGET_SECONDS=60

# Only slots that actually answer. See the latency table in section 7.
AI_CHAT_CHAIN=nemotron_bolt,step_preview,mistral_large
AI_EXPLAIN_CHAIN=nemotron_bolt,step_preview,mistral_large
AI_PROFESSIONAL_CHAIN=nemotron_bolt,step_preview,mistral_large

# OpenRouter needs BOTH a key and an explicit model id, otherwise it is skipped.
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_API_KEY=<openrouter-key>
OPENROUTER_MODEL=
```

Notes:

- Appending to `backend/.env` is safer than rewriting it: the file also holds
  `FRED_API_KEY`, and rewriting it can silently disable the data pipeline.
  After editing, confirm the variable *names* are all still present.
- `AI_CORS_ORIGINS` must contain the exact origin the browser uses. `*` is
  rejected at startup, and a mismatch shows up in the UI as unreachable.
- `backend/.env` is matched by `.env` in `.gitignore` (verified with
  `git check-ignore -v backend/.env`).

---

## 2. Probe before trusting the chain

```bash
cd backend
PYTHONPATH=src python -m otra_ai.probe            # catalog only, no completions
PYTHONPATH=src python -m otra_ai.probe --live     # one minimal completion per slot
```

Measured on 2026-11-09:

```
slot             catalog   live      model
nemotron_bolt    listed    ok        nvidia/nemotron-3.5-bolt-e4b
gpt_oss          listed    timeout   openai/gpt-oss-20b
mistral_large    listed    ok        mistralai/mistral-large-4-1t-a52b
step_preview     listed    ok        stepfun-ai/step-5-preview
muse_glimmer     listed    timeout   meta/muse-glimmer-30b
```

`catalog listed` means the id exists for that account; `live ok` means a real
completion came back. Exit code `2` with no provider message means no key is
configured at all; that is configuration, not a code failure.

---

## 3. Start the service

```bash
cd backend
PYTHONPATH=src python -m otra_ai          # serves http://127.0.0.1:8787
```

The chat only works while this process runs. The site alone (Astro) is not the
AI service, which is why the UI says "not reachable" when it is stopped.

```bash
curl -s http://127.0.0.1:8787/readyz
# {"status":"ready","snapshot":true,"ai_enabled":true,"providers_configured":5,"reason":null}

curl -s http://127.0.0.1:8787/api/v1/ai/status | python -m json.tool
# chat_ready: true, snapshot.series: 60, providers.<slot>.available: true
```

`503 degraded` with `reason: no_provider_configured` is the honest zero-key
state. Do not treat it as a crash.

---

## 4. Verify a real streamed answer

```bash
curl -s -N -X POST http://127.0.0.1:8787/api/v1/ai/chat \
  -H 'Content-Type: application/json' \
  -H 'Origin: http://localhost:4173' \
  -H 'X-OTRA-Session: verify-session-0001' \
  -d '{"route":"/research","series":[],"messages":[{"role":"user","content":"What is US CPI year-over-year and the policy rate in the published snapshot?"}]}'
```

Expected shape, measured 2026-11-09 (1.4–2.3 s):

```
event: meta      {"attempt":1,"fallback":false}
event: delta     {"text":"The"}            ... 65–67 deltas
event: done      {"ok":true,"latency_ms":1431}
```

Pass conditions: at least one `delta`, one `done`, no `error`, and only figures
that appear in the snapshot (`us.cpi_yoy` 3.71725 %, `us.policy_rate` 3.88 %,
`us.unemployment` 4.2 %, `mkt.us10y` 4.94 %, `us.gdp_growth` 2.16 %).

A `meta` with `"fallback": true` means the previous slot failed. That is the
chain working, but check the service log for `ai.chat_failed` and remove a
chronically failing slot from the chain.

---

## 5. Verify Explain for all three audiences

```bash
for aud in student teacher professional; do
  curl -s -X POST http://127.0.0.1:8787/api/v1/ai/explain \
    -H 'Content-Type: application/json' \
    -H 'X-OTRA-Session: verify-session-0002' \
    -d "{\"id\":\"us.cpi_yoy\",\"route\":\"/markets/us/cpi\",\"section\":\"Consumer prices\",\"audience\":\"$aud\",\"series\":[\"us.cpi_yoy\",\"us.policy_rate\"]}" \
  | python -c "import json,sys;d=json.load(sys.stdin);print('$aud',d['meta']['provider'],d['meta']['latency_ms'],d['meta']['fallback_used'])"
done
```

Pass conditions: three `200`s, distinct prose per audience, `fallback_used:
false` on a healthy provider.

If a slot logs `ai.invalid_output ... kind=malformed`, it means the response
failed the numeric guard or the JSON contract. Do **not** set
`AI_STRICT_NUMBERS=false`; fix the prompt (`backend/src/otra_ai/prompts.py`)
so the model copies figures verbatim instead of calculating them, then bump
`PROMPT_VERSION`.

---

## 6. Verify in the browser

1. `npm run dev` (starts the AI runtime on `127.0.0.1:8787` and the site on
   `http://localhost:4173`; use `npm run dev:web` if the runtime is already up).
2. Open `/research`.
3. Expect the status chip to read `AI service online` and no "not reachable"
   notice. The composer enables as soon as you type.
4. Ask for a snapshot figure, then ask a follow-up that depends on the first
   answer. Both must stream and stay in the transcript.

If the page loads but the chip is offline while `/readyz` is `200`, the cause is
almost always an origin mismatch (`AI_CORS_ORIGINS`) or the built page's CSP
`connect-src` not including the runtime origin. `astro.config.mjs` now adds both
loopback spellings (`127.0.0.1` and `localhost`) on the configured port, and the
client always dials `127.0.0.1`, so the two can no longer disagree.

---

## 7. Model guidance (measured, not guessed)

| Slot | Model | First byte / total | Usable in chat |
|---|---|---|---|
| `nemotron_bolt` | `nvidia/nemotron-3.5-bolt-e4b` | 0.55–0.68 s | yes, primary |
| `mistral_large` | `mistralai/mistral-large-4-1t-a52b` | 3–5 s through the Brain; intermittently hangs past 90 s | fallback only |
| `step_preview` | `stepfun-ai/step-5-preview` | 30.5 s to first byte | last resort |
| `muse_glimmer` | `meta/muse-glimmer-30b` | 62 s for 64 tokens | no |
| `gpt_oss` | `openai/gpt-oss-20b` | no response within 120 s | no |

Keep unusable slots configured but out of the chains, so re-enabling is one
config line rather than a code change.

---

## 8. Regression gates

```bash
cd backend && python -m pytest -o addopts="" -q      # 499 passed
cd .. && npm test                                    # 78 passed
npm run typecheck                                    # 0 errors
npm run lint                                         # clean
npm run build                                        # 107 pages
node scripts/secret-scan.mjs                         # clean
git status --porcelain | grep -E '\.env$'            # must print nothing
```

---

## 9. Troubleshooting map

| Symptom | Cause | Fix |
|---|---|---|
| UI: "local AI service is not reachable" | `otra_ai` process not running | start it; confirm `/readyz` |
| `/readyz` 503 `no_provider_configured` | no key resolved for any slot | set `NVIDIA_API_KEY` in `backend/.env`, restart |
| Explain/chat `503 ai_unavailable` | every slot failed or is cooling down | read `ai.*` lines in the log; check probe |
| `401`/`403` from provider | revoked, mistyped or unentitled key | issue a new key; re-probe |
| `429` | provider quota | lower request rate; the circuit backs off |
| `ai_timeout` | provider slower than the budget | remove the slot from the chain or raise the timeout |
| `422` on chat | conversation over `AI_MAX_INPUT_CHARS` | the client trims history; if calling by hand, shorten it |
| `ai.invalid_output` | invented numbers or non-JSON | tighten the prompt, keep the guard |
| `503 tts_unavailable` | TTS not configured | set all five `TTS_*` values; the browser speaks locally meanwhile |
| Browser offline chip, `/readyz` 200 | origin/CSP mismatch | align `AI_CORS_ORIGINS` and `connect-src` |
