#!/usr/bin/env node
//
// Secret scan over every file tracked by git. Plain Node ESM, no dependencies.
// Run it from anywhere inside the repository: `node scripts/secret-scan.mjs`.
//
// Rules
//   1. No `.env` / `.env.*` file may be tracked (`.env.example` is allowed).
//   2. No tracked text file may contain a credential-shaped string:
//        - AWS access key id ......... AKIA[0-9A-Z]{16}
//        - PEM private-key header .... -----BEGIN ... PRIVATE KEY-----
//        - GitHub token .............. gh[pousr]_[A-Za-z0-9]{20,}
//        - OpenAI-style key .......... sk-[A-Za-z0-9]{20,}
//        - a non-empty assignment of a provider key that backend/.env.example
//          declares with an empty value (e.g. FRED_API_KEY=<value>)
//
// Every hit is printed as `path:line [rule] sample` and the process exits 1;
// a clean tree exits 0. Files that are not valid UTF-8 or contain NUL bytes
// are treated as binary and skipped.
//
// Allowlist (.github/secret-scan-allow.txt)
//   One entry per line: "<path> <rule>" (rule may be "*"). A matching finding
//   is printed as [allowlisted] and does not fail the scan, so it stays
//   visible in CI logs instead of quietly disappearing. Entries must only ever
//   name files containing *synthetic* credential-shaped strings (masking test
//   vectors). The `tracked-env-file` rule cannot be allowlisted at all.
//   Entries that no longer match anything are reported as stale.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { basename, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const utf8 = new TextDecoder('utf-8', { fatal: true });

/** @type {{file: string, line: number | null, rule: string, detail: string}[]} */
const findings = [];
/** @type {{file: string, line: number | null, rule: string, detail: string}[]} */
const allowlisted = [];

function report(file, line, rule, detail) {
  findings.push({ file, line, rule, detail });
}

function sample(line) {
  const flat = line.trim().replace(/\s+/g, ' ');
  return flat.length > 160 ? `${flat.slice(0, 157)}...` : flat;
}

// --- every file git tracks -------------------------------------------------

let tracked;
try {
  tracked = execFileSync('git', ['ls-files', '-z'], {
    cwd: root,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  }).split('\0');
} catch (error) {
  console.error(`[secret-scan] git ls-files failed: ${error.message}`);
  process.exit(1);
}
const files = tracked.filter((name) => name.length > 0);

// --- rule 1: environment files must never be tracked -----------------------

for (const file of files) {
  const name = basename(file);
  if (/^\.env(\..+)?$/.test(name) && name !== '.env.example') {
    report(file, null, 'tracked-env-file', 'environment file is tracked by git');
  }
}

// --- rules 2..5: credential shapes in tracked text -------------------------

const SHAPES = [
  { rule: 'aws-access-key', re: /\bAKIA[0-9A-Z]{16}\b/ },
  { rule: 'private-key-block', re: /-----BEGIN( [A-Za-z0-9]+)* PRIVATE KEY-----/ },
  { rule: 'github-token', re: /\bgh[pousr]_[A-Za-z0-9]{20,}\b/ },
  { rule: 'openai-style-key', re: /\bsk-[A-Za-z0-9]{20,}\b/ },
];

// The example file declares which provider keys exist; the credential ones are
// either empty there or credential-shaped by name. Assigning one a real value
// anywhere in a tracked file is a hit.
const credentialKeys = new Set();
try {
  const example = readFileSync(join(root, 'backend', '.env.example'), 'utf8');
  for (const line of example.split(/\r?\n/)) {
    const match = /^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(line);
    if (!match) continue;
    const key = match[1];
    const value = match[2].trim();
    const credentialShaped = /(_API_?KEY|_TOKEN|_SECRET|_PASSWORD|_CREDENTIALS?)$/i.test(key);
    if (value === '' || value.startsWith('#') || credentialShaped) {
      credentialKeys.add(key);
    }
  }
} catch (error) {
  console.error(`[secret-scan] cannot read backend/.env.example: ${error.message}`);
  process.exit(1);
}

// Values that are obviously not a live credential do not count.
function isPlaceholder(rawValue) {
  const value = rawValue.trim();
  if (value === '' || value.startsWith('#')) return true;
  const unquoted = value.replace(/^['"]|['"]$/g, '');
  if (unquoted === '') return true;
  if (unquoted.startsWith('$')) return true; // $VAR / ${VAR}
  if (/^<.*>$/.test(unquoted)) return true; // <your-key-here>
  return /^(your[-_].*|changeme|x+|placeholder|example|redacted|dummy|none|null)$/i.test(unquoted);
}

let scanned = 0;
let skipped = 0;
const seen = new Set();

for (const file of files) {
  let buffer;
  try {
    buffer = readFileSync(join(root, file));
  } catch (error) {
    if (error.code === 'ENOENT') continue; // deleted in the worktree; nothing to scan
    report(file, null, 'unreadable', error.message);
    continue;
  }
  if (buffer.includes(0)) {
    skipped += 1; // binary: NUL byte
    continue;
  }
  let text;
  try {
    text = utf8.decode(buffer);
  } catch {
    skipped += 1; // binary: not valid UTF-8
    continue;
  }
  scanned += 1;

  const lines = text.split(/\r?\n/);
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    for (const shape of SHAPES) {
      if (!shape.re.test(line)) continue;
      const key = `${file}\u0000${i + 1}\u0000${shape.rule}`;
      if (seen.has(key)) continue;
      seen.add(key);
      report(file, i + 1, shape.rule, sample(line));
    }
    const assignment = /^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(line);
    if (assignment && credentialKeys.has(assignment[1]) && !isPlaceholder(assignment[2])) {
      const key = `${file}\u0000${i + 1}\u0000provider-key-assignment`;
      if (!seen.has(key)) {
        seen.add(key);
        report(file, i + 1, 'provider-key-assignment', sample(line));
      }
    }
  }
}

// --- allowlist -------------------------------------------------------------
// Deliberate synthetic strings (masking test vectors) stay visible in the log
// without failing the build. Nothing else can be excused.

const ALLOWLIST_PATH = join(root, '.github', 'secret-scan-allow.txt');
/** @type {{path: string, rule: string}[]} */
const allowlist = [];
if (existsSync(ALLOWLIST_PATH)) {
  for (const raw of readFileSync(ALLOWLIST_PATH, 'utf8').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const parts = line.split(/\s+/);
    if (parts.length !== 2 || !parts[0] || !parts[1]) {
      console.error(`[secret-scan] malformed allowlist entry: ${raw}`);
      process.exit(1);
    }
    allowlist.push({ path: parts[0], rule: parts[1] });
  }
}

const usedAllowlistEntries = new Set();
function isAllowlisted(finding) {
  if (finding.rule === 'tracked-env-file') return false; // never excusable
  for (let i = 0; i < allowlist.length; i += 1) {
    const entry = allowlist[i];
    if (entry.path !== finding.file) continue;
    if (entry.rule !== '*' && entry.rule !== finding.rule) continue;
    usedAllowlistEntries.add(i);
    return true;
  }
  return false;
}

const blocking = findings.filter((finding) => {
  const allowed = isAllowlisted(finding);
  if (allowed) allowlisted.push(finding);
  return !allowed;
});

if (allowlisted.length > 0) {
  for (const finding of allowlisted) {
    const where = finding.line === null ? finding.file : `${finding.file}:${finding.line}`;
    console.log(`[secret-scan] [allowlisted] ${where} [${finding.rule}] ${finding.detail}`);
  }
}

const staleEntries = allowlist.filter((_, index) => !usedAllowlistEntries.has(index));
for (const entry of staleEntries) {
  console.warn(
    `[secret-scan] stale allowlist entry (no match): ${entry.path} ${entry.rule}`,
  );
}

if (blocking.length > 0) {
  for (const finding of blocking) {
    const where = finding.line === null ? finding.file : `${finding.file}:${finding.line}`;
    console.error(`[secret-scan] ${where} [${finding.rule}] ${finding.detail}`);
  }
  console.error(
    `[secret-scan] ${blocking.length} finding(s) in ${scanned} tracked text file(s); ` +
      `${allowlisted.length} allowlisted; ${skipped} binary file(s) skipped`,
  );
  process.exit(1);
}

console.log(
  `[secret-scan] clean: ${scanned} tracked text file(s) scanned, ` +
    `${allowlisted.length} allowlisted, ${skipped} binary file(s) skipped` +
    (staleEntries.length > 0 ? `, ${staleEntries.length} stale allowlist entr(ies)` : ''),
);
