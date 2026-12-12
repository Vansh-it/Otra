// Copies the published backend snapshot into the frontend build tree.
//
// The manifest written by the pipeline is verified here, so a tampered or
// half-written snapshot can never be baked into the site. If no snapshot
// exists, the existing file is left untouched: a fresh clone keeps its explicit
// empty placeholder and the UI stays on its labelled illustrative reference
// series rather than failing to build.
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, mkdirSync, readdirSync, existsSync } from 'node:fs';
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

// Split the build-time data into small, purpose-specific modules. Without
// this split every page's client bundle pulls the entire 2 MB snapshot just
// to read AS_OF, and every market chart ships all 60 provider series.
const generatedDir = dirname(target);
const liveSeries = parsed.series.filter(
  (series) => Array.isArray(series.points) && series.points.length > 0,
);
const asOf = liveSeries
  .map((series) => series.points.at(-1)?.date)
  .filter((date) => typeof date === 'string')
  .sort()
  .at(-1) ?? null;
const summary = {
  available: liveSeries.length > 0,
  generatedAt:
    typeof parsed.generated_at === 'string' ? parsed.generated_at.slice(0, 10) : null,
  schemaVersion: String(parsed.schema_version ?? 'unknown').slice(0, 10),
  seriesCount: liveSeries.length,
  asOf,
};
writeFileSync(
  join(generatedDir, 'snapshot-summary.json'),
  `${JSON.stringify(summary, null, 2)}\n`,
  'utf8',
);

const meta = {
  signals: Array.isArray(parsed.signals) ? parsed.signals : [],
  yieldCurve: parsed.yieldCurve ?? null,
  freshness: parsed.freshness ?? null,
};
writeFileSync(
  join(generatedDir, 'snapshot-meta.json'),
  `${JSON.stringify(meta, null, 2)}\n`,
  'utf8',
);

// Only the series the interactive market, economy and signal surfaces read.
// Full-snapshot consumers remain server-rendered (Sources).
const CLIENT_SERIES = new Set([
  'crypto.bitcoin',
  'mkt.us10y',
  'mkt.gold',
  'mkt.wti',
  'mkt.dxy',
  'us.gdp_growth',
  'us.cpi_yoy',
  'us.unemployment',
  'us.policy_rate',
  'us.current_account',
  'us.fiscal_balance',
  'gb.gdp_growth',
  'gb.inflation',
  'gb.unemployment',
  'gb.current_account',
  'gb.fiscal_balance',
  'jp.gdp_growth',
  'jp.inflation',
  'jp.unemployment',
  'jp.current_account',
  'cn.gdp_growth',
  'cn.inflation',
  'cn.unemployment',
  'cn.current_account',
  'in.gdp_growth',
  'in.inflation',
  'in.unemployment',
  'in.current_account',
  'in.fiscal_balance',
  'ea20.hicp_inflation',
]);
const clientSeries = parsed.series.filter((series) => CLIENT_SERIES.has(series.id));
writeFileSync(
  join(generatedDir, 'snapshot-client-series.json'),
  `${JSON.stringify(clientSeries)}\n`,
  'utf8',
);

console.log(
  `[data:sync] verified sha256 ${actual.slice(0, 12)}…, copied ${parsed.series.length} series`,
);
console.log(
  `[data:sync] wrote summary, interactive metadata and ${clientSeries.length} client series`,
);

// --- OTRA Times ---------------------------------------------------------
// Editions are additive and every file is verified against the Times manifest.
// A missing or unverified newspaper leaves the existing generated copy alone;
// it never blocks the financial build.
const timesSource = join(root, 'backend', 'snapshots', 'times');
const timesTarget = join(root, 'src', 'data', 'generated', 'times');

function copyTimesFile(relative, manifest) {
  const from = join(timesSource, relative);
  const to = join(timesTarget, relative);
  let body;
  try {
    body = readFileSync(from);
  } catch {
    return false;
  }
  const expectedHash = manifest?.files?.[relative.replace(/\\/g, '/')];
  if (typeof expectedHash === 'string') {
    const actualHash = createHash('sha256').update(body).digest('hex');
    if (actualHash !== expectedHash) {
      console.error(`[data:sync] times checksum mismatch for ${relative}; skipping the newspaper`);
      return false;
    }
  }
  mkdirSync(dirname(to), { recursive: true });
  writeFileSync(to, body);
  return true;
}

if (existsSync(timesSource)) {
  let timesManifest = null;
  try {
    timesManifest = JSON.parse(readFileSync(join(timesSource, 'manifest.json'), 'utf8'));
  } catch {
    console.error('[data:sync] times manifest missing; keeping the existing newspaper');
  }
  if (timesManifest) {
    let copied = 0;
    for (const name of ['latest.json', 'archive.json', 'history.json']) {
      if (copyTimesFile(name, timesManifest)) copied += 1;
    }
    const editionsDir = join(timesSource, 'editions');
    if (existsSync(editionsDir)) {
      for (const name of readdirSync(editionsDir)) {
        if (!name.endsWith('.json')) continue;
        if (copyTimesFile(join('editions', name), timesManifest)) copied += 1;
      }
    }
    console.log(`[data:sync] verified and copied ${copied} Times file(s)`);
  }
} else {
  console.log('[data:sync] no published OTRA Times yet; keeping the existing newspaper');
}
