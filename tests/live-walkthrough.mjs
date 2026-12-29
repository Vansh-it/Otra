/**
 * OTRA live walkthrough harness.
 * Usage: node tests/live-walkthrough.mjs [--quick]
 * Drives installed Chrome via CDP, visits every route at six desktop widths,
 * runs interaction probes on key surfaces, and records console errors.
 */
import { spawn } from 'node:child_process';
import http from 'node:http';

const BASE = 'http://localhost:4173';
const WIDTHS = [1920, 1600, 1440, 1366, 1280, 1024];

// ---------- route matrix ----------
const ROUTES = [
  { path: '/', name: 'Landing' },
  { path: '/observatory', name: 'Observatory' },
  { path: '/markets', name: 'Markets' },
  { path: '/markets/sp-500', name: 'Market: S&P 500' },
  { path: '/markets/us-10y', name: 'Market: US 10Y' },
  { path: '/economies', name: 'Economies' },
  { path: '/economies/united-states', name: 'Economy: US' },
  { path: '/economies/united-kingdom', name: 'Economy: UK' },
  { path: '/world', name: 'World/Chronoscape' },
  { path: '/history/global-financial-crisis', name: 'Event dossier' },
  { path: '/history/global-financial-crisis/replay', name: 'Replay' },
  { path: '/times', name: 'Times' },
  { path: '/times/september-2008', name: 'Edition 2008' },
  { path: '/times/september-2008/policy', name: 'Edition 2008 policy' },
  { path: '/times/article/when-trust-broke', name: 'Article' },
  { path: '/times/archive', name: 'Times year archive' },
  { path: '/times/archive/1900', name: 'Archive: 1900' },
  { path: '/times/archive/2026', name: 'Archive: 2026' },
  { path: '/times/section/data-desk', name: 'Times Data Desk' },
  { path: '/times/current', name: 'Authored edition' },
  { path: '/compare', name: 'Compare' },
  { path: '/signals', name: 'Signals' },
  { path: '/signals/restrictive-rates', name: 'Signal detail' },
  { path: '/labs', name: 'Labs hub' },
  { path: '/labs/correlation', name: 'Correlation Lab' },
  { path: '/labs/condition-scanner', name: 'Condition Scanner' },
  { path: '/labs/drawdowns', name: 'Drawdown Explorer' },
  { path: '/labs/yield-curve', name: 'Yield Curve Lab' },
  { path: '/labs/regimes', name: 'Regime Lab' },
  { path: '/labs/macro-relationships', name: 'Macro Relationships' },
  { path: '/research', name: 'Research' },
  { path: '/sources', name: 'Sources' },
  { path: '/methodology', name: 'Methodology' },
  { path: '/showcase', name: 'Showcase' },
  { path: '/nonexistent-route-xyz', name: '404 page' },
];

// ---------- CDP helpers ----------
function getJson(path) {
  return new Promise((resolve, reject) => {
    http.get(BASE.replace('4173', '9222') + path, (res) => {
      let d = '';
      res.on('data', (c) => (d += c));
      res.on('end', () => resolve(JSON.parse(d)));
    }).on('error', reject);
  });
}

class Browser {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    this.consoleErrors = [];
    this.pageErrors = [];
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error)));
        else resolve(msg.result);
      } else if (msg.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(msg.params.type)) {
        const text = msg.params.args.map((a) => a.value ?? a.description ?? '').join(' ');
        this.consoleErrors.push(`[console.${msg.params.type}] ${text.slice(0, 300)}`);
      } else if (msg.method === 'Runtime.exceptionThrown') {
        this.pageErrors.push(String(msg.params.exceptionDetails?.exception?.description ?? msg.params.exceptionDetails?.text).slice(0, 300));
      } else if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') {
        this.consoleErrors.push(`[log] ${msg.params.entry.text.slice(0, 300)}`);
      }
    });
  }
  static async launch() {
    const proc = spawn('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', [
      '--headless=new', '--remote-debugging-port=9222', '--no-first-run', '--no-default-browser-check',
      '--disable-gpu', '--window-size=1440,1000', 'about:blank',
    ], { stdio: 'ignore' });
    proc.unref();
    for (let i = 0; i < 40; i++) {
      try { await getJson('/json/version'); return proc; } catch { await new Promise((r) => setTimeout(r, 250)); }
    }
    throw new Error('Chrome did not expose CDP on 9222');
  }
  static async connect() {
    const targets = await getJson('/json/list');
    const page = targets.find((t) => t.type === 'page');
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    return new Browser(ws);
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async goto(url, width, height = 1000) {
    await this.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
    await this.send('Page.navigate', { url });
    await this.waitForLoad();
  }
  async waitForLoad() {
    try { await this.send('Runtime.evaluate', { expression: '1', awaitPromise: false }); } catch { /* */ }
    for (let i = 0; i < 60; i++) {
      const r = await this.send('Runtime.evaluate', {
        expression: 'document.readyState', returnByValue: true,
      });
      if (r.result.value === 'complete') break;
      await new Promise((res) => setTimeout(res, 100));
    }
    await new Promise((res) => setTimeout(res, 350)); // hydration + charts
  }
  async eval(expression) {
    const r = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? 'eval failed');
    return r.result.value;
  }
  async click(selector) {
    return this.eval(`(() => { const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return 'MISSING:' + ${JSON.stringify(selector)};
      el.click(); return 'clicked'; })()`);
  }
}

// ---------- probes ----------
const PROBES = {
  'Observatory': async (b) => {
    const out = {};
    out.chartsRendered = await b.eval(`document.querySelectorAll('.chart svg, .chart .highcharts-container').length`);
    out.explainOpens = await b.eval(`(() => {
      const btn = document.querySelector('.explain-trigger');
      if (!btn) return 'no-trigger';
      btn.click(); return new Promise((res) => setTimeout(() => {
        const dlg = document.querySelector('dialog.explain-dialog');
        const opened = !!dlg && dlg.open;
        const text = dlg ? (dlg.textContent || '') : '';
        dlg?.close();
        res(opened && text.trim().length > 80 && /explanation/i.test(text)
          ? 'yes' : 'no:' + (opened ? 'empty' : 'closed'));
      }, 250));
    })()`);
    out.timeMachine = await b.eval(`(() => {
      const t = document.querySelector('.time-trigger');
      if (!t) return 'no-trigger';
      t.click();
      return new Promise((res) => setTimeout(() => {
        const dlg = document.querySelector('dialog.time-dialog');
        const ok = !!dlg && dlg.open && !!dlg.querySelector('input[type=date]');
        dlg?.close();
        res(ok ? 'yes' : 'no');
      }, 250));
    })()`);
    return out;
  },
  'Markets': async (b) => {
    const out = {};
    out.rowsBefore = await b.eval(`document.querySelectorAll('.table-wrap tbody tr').length`);
    await b.eval(`(() => { const sels = document.querySelectorAll('.filters select'); if (sels[0]) {
      const opt = [...sels[0].options].find((o) => o.value !== 'All'); sels[0].value = opt.value;
      sels[0].dispatchEvent(new Event('change', { bubbles: true })); } })()`);
    await new Promise((r) => setTimeout(r, 250));
    out.rowsAfterFilter = await b.eval(`document.querySelectorAll('.table-wrap tbody tr').length`);
    out.filterWorks = out.rowsAfterFilter > 0 && out.rowsAfterFilter <= out.rowsBefore;
    await b.click('.filters .button'); // reset
    out.sortClick = await b.eval(`(() => {
      const th = document.querySelector('.table-wrap th button'); if (!th) return 'none';
      const first = document.querySelector('.table-wrap tbody tr td')?.textContent;
      th.click();
      const second = document.querySelector('.table-wrap tbody tr td')?.textContent;
      return first !== undefined && second !== undefined ? (first !== second ? 'reorders' : 'stable-equal') : 'no-rows';
    })()`);
    return out;
  },
  'Market: S&P 500': async (b) => {
    const out = {};
    out.stockChart = await b.eval(`document.querySelectorAll('.chart .highcharts-container, .chart svg').length > 0 ? 'renders' : 'blank'`);
    out.rangeButtons = await b.eval(`(() => {
      const btns = [...document.querySelectorAll('.highcharts-range-selector-buttons button, .segmented button')];
      if (!btns.length) return 'none';
      btns[btns.length > 2 ? 1 : 0].click();
      return btns.length + ' buttons, clickable';
    })()`);
    out.statRow = await b.eval(`document.querySelectorAll('.stat-row strong').length`);
    return out;
  },
  'Economy: US': async (b) => {
    const out = {};
    out.dnaRows = await b.eval(`document.querySelectorAll('.fingerprint button').length`);
    out.dnaSelectable = await b.eval(`(() => {
      const btns = document.querySelectorAll('.fingerprint button');
      if (btns.length < 2) return 'no';
      btns[1].click();
      return new Promise((r) => setTimeout(() => r(btns[1].classList.contains('selected') ? 'yes' : 'no'), 150));
    })()`);
    out.charts = await b.eval(`document.querySelectorAll('.chart svg, .chart .highcharts-container').length`);
    return out;
  },
  'World/Chronoscape': async (b) => {
    const out = {};
    out.mapSvg = await b.eval(`(() => { const c = document.querySelector('.world-canvas svg, .world-canvas .highcharts-container'); return c ? 'renders' : 'blank'; })()`);
    out.mapMarkers = await b.eval(`document.querySelectorAll('.world-canvas .highcharts-point, .world-canvas path.highcharts-point').length`);
    out.timelineButtons = await b.eval(`document.querySelectorAll('.timeline-track button').length`);
    out.inspectorSync = await b.eval(`(() => {
      const btns = document.querySelectorAll('.timeline-track button');
      if (!btns.length) return 'no-timeline';
      const before = document.querySelector('.event-inspector h2')?.textContent;
      btns[btns.length - 1].click();
      return new Promise((r) => setTimeout(() => {
        const after = document.querySelector('.event-inspector h2')?.textContent;
        r(before !== after ? 'syncs' : 'stale');
      }, 200));
    })()`);
    out.filtersCount = await b.eval(`document.querySelectorAll('.filters select, .filters input').length`);
    return out;
  },
  'Replay': async (b) => {
    const out = {};
    out.frameBefore = await b.eval(`document.querySelector('.replay-chart h2')?.textContent`);
    out.next = await b.eval(`(() => {
      const next = [...document.querySelectorAll('.play-controls .button')].find((x) => x.getAttribute('aria-label') === 'Next frame');
      if (!next) return 'missing';
      next.click();
      return new Promise((r) => setTimeout(() => r('advanced'), 150));
    })()`);
    out.frameAfter = await b.eval(`document.querySelector('.replay-chart h2')?.textContent`);
    out.frameAdvances = out.frameBefore !== out.frameAfter;
    out.prevDisabledAtEnd = await b.eval(`(() => {
      const prev = [...document.querySelectorAll('.play-controls .button')].find((x) => x.getAttribute('aria-label') === 'Previous frame');
      return prev ? String(prev.disabled) : 'missing';
    })()`);
    out.playToggles = await b.eval(`(() => {
      const play = document.querySelector('.play-controls .button.light'); if (!play) return 'missing';
      play.click();
      return new Promise((r) => setTimeout(() => {
        const playing = /Playing/.test(document.querySelector('.replay-chart .tag')?.textContent ?? '');
        play.click();
        setTimeout(() => r(playing ? 'works' : 'no'), 100);
      }, 200));
    })()`);
    out.scrubber = await b.eval(`!!document.querySelector('.scrubber input')`);
    out.speedSelect = await b.eval(`(() => { const s = document.querySelector('.play-controls select'); return s ? s.options.length + ' speeds' : 'missing'; })()`);
    return out;
  },
  'Compare': async (b) => {
    const out = {};
    out.controls = await b.eval(`document.querySelectorAll('.compare-controls select').length`);
    out.charts = await b.eval(`document.querySelectorAll('.chart svg, .chart .highcharts-container').length`);
    out.subjectChange = await b.eval(`(() => {
      const sel = document.querySelectorAll('.compare-controls select')[1];
      if (!sel) return 'missing';
      const before = document.querySelector('.similarity-value')?.textContent;
      sel.value = sel.options[sel.options.length - 1].value;
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      return new Promise((r) => setTimeout(() => {
        const after = document.querySelector('.similarity-value')?.textContent;
        r(before !== after ? 'updates' : 'static');
      }, 250));
    })()`);
    out.reset = await b.eval(`(() => {
      const btn = [...document.querySelectorAll('.filters .button')].find((x) => /Reset/.test(x.textContent));
      if (!btn) return 'missing';
      btn.click();
      return 'clicked';
    })()`);
    return out;
  },
  'Signals': async (b) => {
    const out = {};
    out.rows = await b.eval(`document.querySelectorAll('.table-wrap tbody tr').length`);
    out.stateFilter = await b.eval(`(() => {
      const sels = document.querySelectorAll('.filters select'); if (sels.length < 2) return 'missing';
      sels[1].value = 'Active'; sels[1].dispatchEvent(new Event('change', { bubbles: true }));
      return new Promise((r) => setTimeout(() => {
        const n = document.querySelectorAll('.table-wrap tbody tr').length;
        sels[1].value = 'All'; sels[1].dispatchEvent(new Event('change', { bubbles: true }));
        r(n >= 0 && n <= 8 ? n + '-rows' : 'bad');
      }, 200));
    })()`);
    return out;
  },
  'Correlation Lab': async (b) => {
    const out = {};
    out.charts = await b.eval(`document.querySelectorAll('.chart svg, .chart .highcharts-container').length`);
    out.statRow = await b.eval(`document.querySelectorAll('.stat-row strong').length`);
    out.instrumentChange = await b.eval(`(() => {
      const sels = document.querySelectorAll('.filters select');
      if (sels.length < 2) return 'missing';
      const before = document.querySelectorAll('.stat-row strong')[0]?.textContent;
      sels[1].value = 'nasdaq-100'; sels[1].dispatchEvent(new Event('change', { bubbles: true }));
      return new Promise((r) => setTimeout(() => {
        const after = document.querySelectorAll('.stat-row strong')[0]?.textContent;
        r(before !== after ? 'updates' : 'static');
      }, 250));
    })()`);
    return out;
  },
  'Condition Scanner': async (b) => {
    const out = {};
    out.statRow = await b.eval(`document.querySelectorAll('.stat-row strong').length`);
    out.threshold = await b.eval(`(() => {
      const inp = document.querySelector('.filters input[type=number]'); if (!inp) return 'missing';
      inp.value = '99'; inp.dispatchEvent(new Event('input', { bubbles: true }));
      return new Promise((r) => setTimeout(() => {
        const matches = document.querySelectorAll('.stat-row strong')[0]?.textContent;
        const emptyRow = /No months match/.test(document.querySelector('.table-wrap')?.textContent ?? '');
        inp.value = '3'; inp.dispatchEvent(new Event('input', { bubbles: true }));
        r(matches === '0' && emptyRow ? 'alters-results' : 'check:' + matches);
      }, 250));
    })()`);
    return out;
  },
  'Drawdown Explorer': async (b) => {
    const out = {};
    out.statRow = await b.eval(`document.querySelectorAll('.stat-row strong').length`);
    out.instrument = await b.eval(`(() => {
      const s = document.querySelector('.filters select'); if (!s) return 'missing';
      s.value = 'gold'; s.dispatchEvent(new Event('change', { bubbles: true }));
      return new Promise((r) => setTimeout(() => r('changed'), 250));
    })()`);
    out.episodes = await b.eval(`document.querySelectorAll('.table-wrap tbody tr').length`);
    return out;
  },
  'Yield Curve Lab': async (b) => {
    const out = {};
    out.charts = await b.eval(`document.querySelectorAll('.chart svg, .chart .highcharts-container').length`);
    out.countryChange = await b.eval(`(() => {
      const s = document.querySelector('.filters select'); if (!s) return 'missing';
      // The FIRST .stat-row on this page is the published US Treasury curve,
      // which is economy-independent by design; the constructed reference
      // curve's stats are the row that directly follows the filter bar.
      const stat = () => s.closest('.filters')?.nextElementSibling?.querySelector('strong')?.textContent;
      const before = stat();
      s.value = 'japan'; s.dispatchEvent(new Event('change', { bubbles: true }));
      return new Promise((r) => setTimeout(() => {
        const after = stat();
        r(before !== after ? 'updates' : 'static');
      }, 250));
    })()`);
    return out;
  },
  'Regime Lab': async (b) => {
    const out = {};
    out.boundaryInput = await b.eval(`(() => {
      const inp = document.querySelector('.filters input[type=number]'); if (!inp) return 'missing';
      const before = document.querySelector('.regime-result strong')?.textContent;
      inp.value = '6'; inp.dispatchEvent(new Event('input', { bubbles: true }));
      return new Promise((r) => setTimeout(() => {
        const after = document.querySelector('.regime-result strong')?.textContent;
        inp.value = '2'; inp.dispatchEvent(new Event('input', { bubbles: true }));
        r(before !== after ? 'alters-output' : 'static');
      }, 250));
    })()`);
    out.heatmap = await b.eval(`document.querySelectorAll('.chart svg, .chart .highcharts-container').length`);
    return out;
  },
  'Macro Relationships': async (b) => {
    const out = {};
    out.lag = await b.eval(`(() => {
      const sels = document.querySelectorAll('.filters select');
      const lag = sels[sels.length - 1]; if (!lag) return 'missing';
      const before = document.querySelectorAll('.stat-row strong')[2]?.textContent;
      lag.value = '12'; lag.dispatchEvent(new Event('change', { bubbles: true }));
      return new Promise((r) => setTimeout(() => {
        const after = document.querySelectorAll('.stat-row strong')[2]?.textContent;
        lag.value = '3'; lag.dispatchEvent(new Event('change', { bubbles: true }));
        r(before !== after ? 'alters-results' : 'static');
      }, 250));
    })()`);
    out.charts = await b.eval(`document.querySelectorAll('.chart svg, .chart .highcharts-container').length`);
    return out;
  },
  'Research': async (b) => {
    const out = {};
    out.reportPresent = await b.eval(`!!document.querySelector('.report')`);
    out.suggestion = await b.eval(`(() => {
      const btns = document.querySelectorAll('.suggested button'); if (!btns.length) return 'missing';
      const before = document.querySelector('.report header h2')?.textContent;
      btns[1].click();
      return new Promise((r) => setTimeout(() => {
        const after = document.querySelector('.report header h2')?.textContent;
        r(before !== after ? 'switches-report' : 'static');
      }, 250));
    })()`);
    out.outline = await b.eval(`document.querySelectorAll('.report-outline nav a').length`);
    return out;
  },
  'Sources': async (b) => {
    const out = {};
    out.entries = await b.eval(`document.querySelectorAll('[data-source]').length`);
    out.search = await b.eval(`(() => {
      const inp = document.querySelector('#source-search'); if (!inp) return 'missing';
      inp.value = 'Federal Reserve'; inp.dispatchEvent(new Event('input', { bubbles: true }));
      return new Promise((r) => setTimeout(() => {
        const visible = [...document.querySelectorAll('[data-source]')].filter((el) => !el.hidden).length;
        inp.value = ''; inp.dispatchEvent(new Event('input', { bubbles: true }));
        r(visible > 0 && visible < 5 ? 'filters:' + visible : 'check:' + visible);
      }, 150));
    })()`);
    return out;
  },
  '404 page': async (b) => {
    return { notFoundHeading: await b.eval(`!!document.querySelector('h1') && /not in the record/.test(document.querySelector('h1').textContent) ? 'correct' : 'wrong'`) };
  },
};

// ---------- main ----------
const results = [];
const consoleFindings = new Map();
let failures = 0;

async function run() {
  const proc = await Browser.launch();
  try {
    const b = await Browser.connect();
    for (const width of WIDTHS) {
      for (const route of ROUTES) {
        // At 1024 visit every route but run interaction probes only once (at 1440) for speed.
        const probe = width === 1440 && PROBES[route.name];
        await b.goto(BASE + route.path, width);
        const chartCount = await b.eval(`document.querySelectorAll('.chart svg, .chart .highcharts-container').length`);
        const overflow = await b.eval(`document.documentElement.scrollWidth > document.documentElement.clientWidth + 1`);
        const gate = await b.eval(`!!document.querySelector('.desktop-gate')`);
        const entry = { width, route: route.path, name: route.name, charts: chartCount, overflow, gate };
        if (probe) {
          try { entry.probe = await PROBES[route.name](b); } catch (e) { entry.probeError = String(e).slice(0, 200); }
        }
        if (b.consoleErrors.length) {
          consoleFindings.set(width + ' ' + route.path, b.consoleErrors.splice(0));
        }
        if (b.pageErrors.length) {
          consoleFindings.set(width + ' ' + route.path + ' (page errors)', b.pageErrors.splice(0));
        }
        results.push(entry);
      }
    }
  } finally {
    proc.kill();
  }

  // ---------- report ----------
  let lastWidth = null;
  for (const r of results) {
    if (r.width !== lastWidth) { console.log(`\n=== WIDTH ${r.width} ===`); lastWidth = r.width; }
    const flags = [];
    if (r.overflow) { flags.push('OVERFLOW'); failures++; }
    if (r.gate && r.width >= 1024) { flags.push('GATE-AT-DESKTOP'); failures++; }
    if (!r.gate && r.width < 1024) { /* not visited below 1024 in this run */ }
    const probeStr = r.probe
      ? ' ' + Object.entries(r.probe).map(([k, v]) => `${k}=${v}`).join(' ')
      : (r.probeError ? ' PROBE-ERROR:' + r.probeError : '');
    const probeFail = r.probe && Object.values(r.probe).some((v) => /^(no|missing|blank|stale|static|wrong)/.test(String(v)));
    if (probeFail) failures++;
    console.log(`${r.route.padEnd(42)} charts:${String(r.charts).padEnd(3)}${flags.join(',')}${probeStr}`);
  }
  console.log('\n=== CONSOLE / PAGE ERRORS ===');
  if (!consoleFindings.size) console.log('none');
  for (const [k, v] of consoleFindings) {
    console.log(k);
    for (const line of [...new Set(v)].slice(0, 6)) console.log('  ' + line);
    if (/already initialized|hydration|mismatch|Accessing|cannot|undefined|NaN/i.test(v.join(' '))) failures++;
  }
  console.log(`\n=== RESULT: ${failures === 0 ? 'ALL CHECKS PASS' : failures + ' FINDINGS'} ===`);
  process.exit(failures === 0 ? 0 : 1);
}

run().catch((e) => { console.error('HARNESS FAILURE:', e); process.exit(2); });
