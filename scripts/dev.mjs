#!/usr/bin/env node
/**
 * One command for the whole local OTRA stack.
 *
 * `npm run dev` previously started only Astro, so every session opened with an
 * AI Brain that had never been launched. This starts both services, points the
 * browser at the runtime the backend actually binds to, reports whether at
 * least one routed provider can really answer, and shuts both processes down
 * together. It never starts a second copy of a service that is already up.
 *
 * Flags:
 *   --web-only   frontend only (no AI runtime)
 *   --ai-only    AI runtime only
 */
import { spawn } from 'node:child_process';
import { createWriteStream, existsSync } from 'node:fs';
import { mkdir } from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BACKEND = path.join(ROOT, 'backend');
const LOG_DIR = path.join(BACKEND, 'logs');
const AI_URL = (process.env.PUBLIC_AI_API_URL || 'http://127.0.0.1:8787').replace(/\/$/, '');
const WEB_PORT = 4173;
const WEB_URL = `http://localhost:${WEB_PORT}`;

const args = new Set(process.argv.slice(2));
const webOnly = args.has('--web-only');
const aiOnly = args.has('--ai-only');

const children = [];
let shuttingDown = false;

function get(url, timeoutMs = 1200) {
  return new Promise((resolve) => {
    const request = http.get(url, { timeout: timeoutMs }, (response) => {
      let body = '';
      response.on('data', (chunk) => (body += chunk));
      response.on('end', () => resolve({ status: response.statusCode ?? 0, body }));
    });
    request.on('timeout', () => request.destroy());
    request.on('error', () => resolve(null));
  });
}

async function waitFor(url, label, timeoutMs = 30000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const response = await get(url);
    if (response) return response;
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
  throw new Error(`${label} did not answer at ${url} within ${timeoutMs / 1000}s`);
}

function prefix(stream, label, log) {
  let buffer = '';
  stream.on('data', (chunk) => {
    const text = chunk.toString();
    log?.write(text);
    buffer += text;
    const lines = buffer.split(/\r?\n/);
    buffer = lines.pop() ?? '';
    for (const line of lines) if (line.trim()) console.log(`[${label}] ${line}`);
  });
}

function pythonBinary() {
  const venv =
    process.platform === 'win32'
      ? path.join(BACKEND, '.venv', 'Scripts', 'python.exe')
      : path.join(BACKEND, '.venv', 'bin', 'python');
  return existsSync(venv) ? venv : process.platform === 'win32' ? 'python' : 'python3';
}

function shutdown(code = 0, reason = '') {
  if (shuttingDown) return;
  shuttingDown = true;
  if (reason) console.log(`\n${reason}`);
  for (const child of children) {
    if (child.exitCode === null && !child.killed) {
      try {
        child.kill(process.platform === 'win32' ? undefined : 'SIGTERM');
      } catch {
        /* already gone */
      }
    }
  }
  setTimeout(() => process.exit(code), 250).unref();
}

process.on('SIGINT', () => shutdown(0, 'Stopping OTRA…'));
process.on('SIGTERM', () => shutdown(0, 'Stopping OTRA…'));

function track(child, label) {
  children.push(child);
  child.on('exit', (code) => {
    if (shuttingDown) return;
    shutdown(code ?? 1, `\n${label} stopped unexpectedly (exit ${code ?? 'unknown'}).`);
  });
}

async function startBackend() {
  const alive = await get(`${AI_URL}/healthz`);
  if (alive) {
    const ready = await get(`${AI_URL}/readyz`);
    console.log(`AI runtime already running at ${AI_URL} (${ready?.status === 200 ? 'ready' : 'not ready'}).`);
    console.log('Not starting a second copy.');
    return;
  }

  if (!existsSync(path.join(BACKEND, '.env'))) {
    console.warn('backend/.env is missing: the runtime will report no provider configured.');
  }
  await mkdir(LOG_DIR, { recursive: true });
  const log = createWriteStream(path.join(LOG_DIR, 'dev-ai.log'), { flags: 'a' });

  const child = spawn(pythonBinary(), ['-m', 'otra_ai'], {
    cwd: BACKEND,
    env: { ...process.env, PYTHONPATH: 'src', PYTHONUNBUFFERED: '1' },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  prefix(child.stdout, 'ai', log);
  prefix(child.stderr, 'ai', log);
  track(child, 'AI runtime');

  try {
    await waitFor(`${AI_URL}/healthz`, 'AI runtime');
  } catch (error) {
    console.error(`\n${error.message}`);
    console.error(`Check ${path.join(LOG_DIR, 'dev-ai.log')} and backend/.venv.`);
    shutdown(1);
    return;
  }

  const ready = await get(`${AI_URL}/readyz`);
  let body = {};
  try {
    body = JSON.parse(ready?.body || '{}');
  } catch {
    /* non-JSON readiness body */
  }
  if (ready?.status === 200) {
    console.log(
      `AI runtime ready at ${AI_URL} · ${body.providers_available}/${body.providers_configured} routed providers available`,
    );
  } else {
    console.warn(
      `AI runtime started at ${AI_URL} but is NOT ready (${body.reason ?? 'unknown'}). ` +
        `${body.providers_configured ?? 0} routed provider(s) configured. ` +
        'Run `npm run ai:status` for detail.',
    );
  }
}

async function startFrontend() {
  const alive = await get(`${WEB_URL}/`);
  if (alive) {
    console.log(`Frontend already running at ${WEB_URL}. Not starting a second copy.`);
    return;
  }
  const astro = path.join(ROOT, 'node_modules', 'astro', 'bin', 'astro.mjs');
  if (!existsSync(astro)) {
    console.error('Astro is not installed. Run `npm install` first.');
    shutdown(1);
    return;
  }
  const child = spawn(
    process.execPath,
    [astro, 'dev', '--host', '0.0.0.0', '--port', String(WEB_PORT)],
    {
      cwd: ROOT,
      env: { ...process.env, PUBLIC_AI_API_URL: AI_URL },
      stdio: 'inherit',
    },
  );
  track(child, 'Frontend');
}

if (!aiOnly) {
  console.log(`OTRA · frontend ${WEB_URL}${webOnly ? '' : ` · AI runtime ${AI_URL}`}\n`);
}
if (!webOnly) await startBackend();
if (!aiOnly) await startFrontend();
if (aiOnly) {
  console.log(`\nAI runtime on ${AI_URL} · Ctrl+C stops it.\n`);
} else {
  console.log(`\nOpen ${WEB_URL} · Ctrl+C stops every service started here.\n`);
}
