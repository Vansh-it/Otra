// Copies the published backend snapshot into the frontend build tree.
//
// The manifest written by the pipeline is verified here, so a tampered or
// half-written snapshot can never be baked into the site. If no snapshot
// exists, the existing file is left untouched: a fresh clone keeps its explicit
// empty placeholder and the UI stays on its labelled illustrative reference
// series rather than failing to build.
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const source = join(root, 'backend', 'snapshots', 'snapshot.json');
const manifestPath = join(root, 'backend', 'snapshots', 'manifest.json');
const target = join(root, 'src', 'data', 'generated', 'snapshot.json');

function fail(message) {
  console.error(`[data:sync] ${message}`);
  console.error('[data:sync] keeping the existing frontend snapshot');
  process.exit(1);
}

let body;
try {
  body = readFileSync(source, 'utf8');
} catch {
  console.log('[data:sync] no published snapshot yet; keeping the existing placeholder');
  process.exit(0);
}

let manifest;
try {
  manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
} catch {
  fail('snapshot manifest is missing or unreadable; refusing to publish unverified data');
}

const expected = manifest?.files?.['snapshot.json'];
if (typeof expected !== 'string') {
  fail('manifest does not declare snapshot.json');
}

const actual = createHash('sha256').update(readFileSync(source)).digest('hex');
if (actual !== expected) {
  fail(`checksum mismatch: manifest ${expected.slice(0, 12)}… actual ${actual.slice(0, 12)}…`);
}

let parsed;
try {
  parsed = JSON.parse(body);
} catch {
  fail('snapshot.json is not valid JSON');
}

if (!Array.isArray(parsed.series)) {
  fail('snapshot.json has no series array');
}

mkdirSync(dirname(target), { recursive: true });
writeFileSync(target, `${JSON.stringify(parsed, null, 2)}\n`, 'utf8');
console.log(
  `[data:sync] verified sha256 ${actual.slice(0, 12)}…, copied ${parsed.series.length} series`,
);
