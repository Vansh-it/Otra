#!/usr/bin/env node
/**
 * Masked AI diagnostics. Prints what the runtime can actually do right now.
 *
 *   node scripts/ai-status.mjs            # backend readiness + provider state
 *   node scripts/ai-status.mjs --probe    # plus one live completion per provider
 *
 * No credential, prompt or upstream response body is ever printed. Exit code 1
 * means the Brain cannot answer a request at this moment.
 */
const BASE = (process.env.PUBLIC_AI_API_URL || 'http://127.0.0.1:8787').replace(/\/$/, '');
const probe = process.argv.includes('--probe');

async function getJson(pathname) {
  const response = await fetch(`${BASE}${pathname}`, {
    signal: AbortSignal.timeout(4000),
    headers: { Accept: 'application/json' },
  });
  return { status: response.status, body: await response.json().catch(() => null) };
}

function line(label, value) {
  console.log(`${label.padEnd(26)} ${value}`);
}

let ready;
let status;
try {
  ready = await getJson('/readyz');
  status = await getJson('/api/v1/ai/status');
} catch {
  line('AI service', `UNREACHABLE at ${BASE}`);
  line('Fix', 'npm run dev   (or: npm run dev:ai)');
  process.exit(1);
}

const s = status.body ?? {};
const r = ready.body ?? {};
line('AI service', `reachable at ${BASE}`);
line('Readiness', ready.status === 200 ? 'READY' : `NOT READY (${r.reason ?? 'unknown'})`);
line('Feature switch', s.enabled && !s.kill_switch ? 'enabled' : 'disabled');
line('Snapshot', s.snapshot?.available ? `${s.snapshot.series} series · ${s.snapshot.generated_at}` : 'unavailable');
line(
  'Providers (routed)',
  `${r.providers_available ?? 0} available / ${r.providers_configured ?? 0} configured`,
);
if (typeof r.providers_configured_total === 'number') {
  line('Credential slots', `${r.providers_configured_total} configured in total`);
}
line('Chat endpoint', s.chat_ready ? 'can answer' : 'cannot answer');
line('Chains', JSON.stringify(s.chains ?? {}));
console.log('');
for (const [key, provider] of Object.entries(s.providers ?? {})) {
  const flags = [
    provider.configured ? 'configured' : 'no-key',
    provider.routed ? 'routed' : 'not-routed',
    provider.available ? 'available' : `cooling ${provider.cooldown_seconds ?? 0}s`,
    provider.last_kind ? `last=${provider.last_kind}` : '',
  ].filter(Boolean);
  line(`  ${key}`, `${provider.model} · ${flags.join(' · ')}`);
}
if (s.research) {
  line('Research', s.research.enabled ? 'external retrieval enabled' : 'OTRA-internal only');
}
if (s.budget) {
  line('Budget today', `${s.budget.requests}/${s.budget.request_limit} requests · ${s.budget.tokens}/${s.budget.token_limit} tokens`);
}

if (probe) {
  console.log('\nLive provider check (one minimal completion each):');
  const response = await fetch(`${BASE}/api/v1/ai/providers/check`, {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      'X-OTRA-Session': `diag-${Date.now().toString(36)}`,
    },
    signal: AbortSignal.timeout(120000),
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    line('Probe failed', `HTTP ${response.status} · ${body?.error?.code ?? 'unknown'}`);
  } else {
    for (const row of body.providers ?? []) {
      line(
        `  ${row.provider}`,
        row.ok ? `ok · ${row.latency_ms}ms` : `failed · ${row.kind ?? 'error'}`,
      );
    }
    line('Any provider usable', body.ready ? 'yes' : 'no');
  }
}

process.exit(ready.status === 200 ? 0 : 1);
