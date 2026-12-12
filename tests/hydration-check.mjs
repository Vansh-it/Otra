/**
 * P3 hydration check — the browser must show exactly what the pipeline published.
 *
 * Runs the built site in headless Chrome over CDP (no extra dependencies) and
 * asserts, for every published signal, that the rendered reading, state and
 * availability match `src/data/generated/snapshot.json` byte-for-byte at the
 * precision the UI displays. It also checks that crisis reconstructions are
 * labelled illustrative, that the sources page reports the real series counts,
 * and that no page raises a console error or an uncaught exception.
 *
 * Requires `npm run preview` on port 4173. Exit 0 = all checks pass.
 */
import { spawn } from 'node:child_process';
import http from 'node:http';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const BASE = 'http://localhost:4173';
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const PORT = 9333;

const snapshot = JSON.parse(
  readFileSync(join(root, 'src', 'data', 'generated', 'snapshot.json'), 'utf8'),
);

const getJson = (path) =>
  new Promise((resolve, reject) => {
    const req = http.get(`http://localhost:${PORT}${path}`, (res) => {
      let body = '';
      res.on('data', (chunk) => (body += chunk));
      res.on('end', () => {
        try {
          resolve(JSON.parse(body));
        } catch (error) {
          reject(error);
        }
      });
    });
    req.on('error', reject);
    req.setTimeout(4000, () => req.destroy(new Error('timeout')));
  });

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// --- browser ----------------------------------------------------------------

async function launch() {
  const proc = spawn(
    CHROME,
    [
      '--headless=new',
      `--remote-debugging-port=${PORT}`,
      '--no-first-run',
      '--no-default-browser-check',
      '--disable-gpu',
      '--window-size=1440,1000',
      'about:blank',
    ],
    { stdio: 'ignore' },
  );
  proc.unref();
  for (let i = 0; i < 60; i += 1) {
    try {
      await getJson('/json/version');
      return proc;
    } catch {
      await sleep(250);
    }
  }
  proc.kill();
  throw new Error('Chrome CDP did not come up');
}

async function connect() {
  const targets = await getJson('/json/list');
  const page = targets.find((target) => target.type === 'page');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = reject;
  });

  let id = 0;
  const pending = new Map();
  const consoleErrors = [];
  const pageErrors = [];
  ws.addEventListener('message', (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message.result);
      pending.delete(message.id);
      return;
    }
    if (message.method === 'Runtime.exceptionThrown') {
      pageErrors.push(
        String(message.params.exceptionDetails?.exception?.description ?? '').slice(0, 300),
      );
    }
    if (message.method === 'Runtime.consoleAPICalled' && message.params.type === 'error') {
      consoleErrors.push(
        message.params.args.map((arg) => arg.value ?? '').join(' ').slice(0, 300),
      );
    }
  });

  const send = (method, params = {}) =>
    new Promise((resolve) => {
      const next = ++id;
      pending.set(next, resolve);
      ws.send(JSON.stringify({ id: next, method, params }));
    });

  await send('Runtime.enable');
  await send('Page.enable');

  return {
    ws,
    send,
    consoleErrors,
    pageErrors,
    async goto(path, { width = 1440, settle = 1200 } = {}) {
      consoleErrors.length = 0;
      pageErrors.length = 0;
      await send('Emulation.setDeviceMetricsOverride', {
        width,
        height: 1000,
        deviceScaleFactor: 1,
        mobile: width < 700,
      });
      await send('Page.navigate', { url: BASE + path });
      await sleep(settle);
    },
    async eval(expression) {
      const result = await send('Runtime.evaluate', {
        expression,
        returnByValue: true,
        awaitPromise: true,
      });
      if (result.exceptionDetails) {
        throw new Error(result.exceptionDetails.exception?.description ?? 'evaluate failed');
      }
      return result.result.value;
    },
  };
}

// --- checks -----------------------------------------------------------------

const failures = [];
function check(label, ok, detail = '') {
  if (!ok) failures.push(`${label}${detail ? ` — ${detail}` : ''}`);
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? `  [${detail}]` : ''}`);
}

const parseNumber = (text) => {
  const match = /-?\d+(?:[.,]\d+)?/.exec(String(text).replace(/\s/g, ''));
  if (!match) return null;
  return Number(match[1] ?? match[0].replace(',', '.'));
};

async function main() {
  const proc = await launch();
  let browser;
  try {
    browser = await connect();

    // 1. Every published signal renders the published reading and state.
    for (const signal of snapshot.signals) {
      await browser.goto(`/signals/${signal.id}`);
      const rendered = await browser.eval(`(() => {
        const strongs = [...document.querySelectorAll('.stat-row strong')];
        return {
          reading: strongs[0]?.textContent?.trim() ?? null,
          state: strongs[1]?.textContent?.trim() ?? null,
          unavailableNote: /No published observation backs this condition/.test(
            document.body.innerText,
          ),
          heading: document.querySelector('h1')?.textContent?.trim() ?? '',
        };
      })()`);

      if (signal.available) {
        const shown = parseNumber(rendered.reading);
        const published = Number(signal.value);
        const matches =
          shown !== null && Math.abs(shown - Number(published.toFixed(2))) <= 0.001;
        check(
          `signal ${signal.id}: reading matches published value`,
          matches,
          `rendered=${rendered.reading} published=${published}`,
        );
        check(
          `signal ${signal.id}: state matches published status`,
          rendered.state === signal.status,
          `rendered=${rendered.state} published=${signal.status}`,
        );
        check(
          `signal ${signal.id}: no unavailable note for a sourced reading`,
          rendered.unavailableNote === false,
        );
      } else {
        check(
          `signal ${signal.id}: rendered as Unavailable`,
          rendered.state === 'Unavailable' && rendered.unavailableNote === true,
          `state=${rendered.state} note=${rendered.unavailableNote}`,
        );
      }
      check(
        `signal ${signal.id}: no console/page errors`,
        browser.consoleErrors.length === 0 && browser.pageErrors.length === 0,
        [...browser.consoleErrors, ...browser.pageErrors].slice(0, 2).join(' | '),
      );
    }

    // 2. The matrix lists every signal with the right availability split.
    await browser.goto('/signals');
    const matrix = await browser.eval(`(() => {
      const rows = [...document.querySelectorAll('.table-wrap tbody tr')];
      return {
        rows: rows.length,
        unavailable: rows.filter((r) => /Unavailable/.test(r.innerText)).length,
        links: rows.filter((r) => r.querySelector('a[href^="/signals/"]')).length,
      };
    })()`);
    const publishedUnavailable = snapshot.signals.filter((s) => !s.available).length;
    check(
      'signal matrix: one row per published signal',
      matrix.rows === snapshot.signals.length && matrix.links === snapshot.signals.length,
      `rendered=${matrix.rows} published=${snapshot.signals.length}`,
    );
    check(
      'signal matrix: unavailable count matches the pipeline',
      matrix.unavailable === publishedUnavailable,
      `rendered=${matrix.unavailable} published=${publishedUnavailable}`,
    );

    // 3. The sources page reports the real series counts.
    await browser.goto('/sources');
    const sources = await browser.eval(`(() => document.body.innerText)()`);
    const withPoints = snapshot.series.filter((s) => s.points.length > 0).length;
    const expected = `${withPoints} of ${snapshot.series.length}`;
    check(
      'sources page: series counts match the snapshot',
      sources.includes(expected),
      `expected "${expected}"`,
    );
    check(
      'sources page: lists a real provider',
      /Federal Reserve|World Bank|Eurostat|European Central Bank|BLS|Treasury/i.test(sources),
    );

    // 4. Crisis reconstructions must be labelled illustrative, not observed.
    await browser.goto('/history/global-financial-crisis/replay', { settle: 1600 });
    const replay = await browser.eval(`document.body.innerText`);
    check(
      'replay: labelled illustrative',
      /illustrative/i.test(replay),
    );
    check(
      'replay: states it is not actual price history',
      /not actual historical prices|not actual price history|not a point-in-time historical data release/i.test(
        replay,
      ),
    );

    await browser.goto('/history/global-financial-crisis', { settle: 1600 });
    const dossier = await browser.eval(`document.body.innerText`);
    check(
      'crisis dossier: constructed path is labelled',
      /constructed values, not historical market observations|Illustrative path · Not actual price history/i.test(
        dossier,
      ),
    );

    // 5. Desktop gate: content visible at desktop width, gate below the threshold.
    await browser.goto('/', { width: 1440 });
    const desktop = await browser.eval(`(() => ({
      gate: !!document.querySelector('.desktop-gate'),
      mainVisible: getComputedStyle(document.getElementById('main')).visibility !== 'hidden',
      charts: document.querySelectorAll('.chart svg, .chart .highcharts-container').length,
      overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
    }))()`);
    check('desktop: no gate at 1440px', desktop.gate === false);
    check('desktop: main content visible', desktop.mainVisible === true);
    check('desktop: charts render', desktop.charts > 0, `charts=${desktop.charts}`);
    check('desktop: no horizontal overflow', desktop.overflow === false);

    await browser.goto('/', { width: 375 });
    const mobile = await browser.eval(`(() => ({
      gate: !!document.querySelector('.desktop-gate'),
      mainHidden: getComputedStyle(document.getElementById('main')).visibility === 'hidden',
    }))()`);
    check('mobile: gate shown below 1024px', mobile.gate === true);
    check('mobile: main content hidden behind the gate', mobile.mainHidden === true);

    // 6. The 404 route is a real 404 page, not a blank render.
    await browser.goto('/nonexistent-route-xyz');
    const missing = await browser.eval(`(() => ({
      heading: document.querySelector('h1')?.textContent?.trim() ?? '',
      status: document.title,
    }))()`);
    check(
      '404: renders the not-found page',
      /not in the record|404|not found/i.test(missing.heading + ' ' + missing.status),
      missing.heading,
    );
    check(
      '404: no console/page errors',
      browser.consoleErrors.length === 0 && browser.pageErrors.length === 0,
      [...browser.consoleErrors, ...browser.pageErrors].slice(0, 2).join(' | '),
    );
  } finally {
    browser?.ws.close();
    proc.kill();
  }

  console.log('');
  if (failures.length) {
    console.log(`HYDRATION CHECK: ${failures.length} FINDINGS`);
    for (const failure of failures) console.log(`  - ${failure}`);
    process.exit(1);
  }
  console.log('HYDRATION CHECK: ALL PASS');
  process.exit(0);
}

main().catch((error) => {
  console.error('HARNESS FAILURE:', error);
  process.exit(2);
});
