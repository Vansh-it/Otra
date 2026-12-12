/** Deep interaction checks: search, Time Machine apply, deep-links, depth switching, fallback actions. */
import { spawn } from 'node:child_process';
import http from 'node:http';

const getJson = (p) =>
  new Promise((res, rej) =>
    http.get('http://localhost:9222' + p, (r) => {
      let d = '';
      r.on('data', (c) => (d += c));
      r.on('end', () => res(JSON.parse(d)));
    }).on('error', rej),
  );

const proc = spawn(
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  ['--headless=new', '--remote-debugging-port=9222', '--no-first-run', '--disable-gpu', '--window-size=1440,1000', 'about:blank'],
  { stdio: 'ignore' },
);
proc.unref();
for (let i = 0; i < 40; i++) {
  try { await getJson('/json/version'); break; } catch { await new Promise((r) => setTimeout(r, 250)); }
}
const targets = await getJson('/json/list');
const ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let id = 0;
const pend = new Map();
const errors = [];
ws.addEventListener('message', (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pend.has(m.id)) { pend.get(m.id)(m.result); pend.delete(m.id); }
  if (m.method === 'Runtime.exceptionThrown') errors.push(String(m.params.exceptionDetails?.exception?.description ?? '').slice(0, 200));
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map((a) => a.value ?? '').join(' ').slice(0, 200));
});
const send = (method, params = {}) => new Promise((res) => { const i = ++id; pend.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
const evalx = async (e) => {
  const r = await send('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true });
  if (!r) throw new Error('EVAL-LOST-CONTEXT');
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? 'eval');
  return r.result.value;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// Navigation can swap the JS context between the click and the read; retry until the new context answers.
async function evalRetry(expression, tries = 12) {
  for (let i = 0; i < tries; i++) {
    try {
      const v = await evalx(expression);
      if (v !== undefined) return v;
    } catch { /* context swapping */ }
    await sleep(250);
  }
  throw new Error('EVAL-RETRY-EXHAUSTED: ' + expression.slice(0, 80));
}
let failures = 0;
const check = (name, ok, detail = '') => {
  if (!ok) failures++;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? ' — ' + detail : ''}`);
};

// 1. Search: open, type, results, Enter navigates
await send('Page.navigate', { url: 'http://localhost:4173/' });
await sleep(1200);
const searchOpen = await evalx(`(() => { document.querySelector('.search-trigger').click();
  return new Promise((r) => setTimeout(() => r(!!document.querySelector('dialog.command-dialog')?.open), 300)); })()`);
check('Search dialog opens', searchOpen === true);
const searchResults = await evalx(`(() => {
  const inp = document.querySelector('dialog.command-dialog input');
  inp.value = 'gold'; inp.dispatchEvent(new Event('input', { bubbles: true }));
  return new Promise((r) => setTimeout(() => r(document.querySelectorAll('.search-results a').length), 250));
})()`);
check('Search returns results', searchResults > 0, searchResults + ' results for "gold"');
const searchHref = await evalx(`document.querySelector('.search-results a')?.getAttribute('href') ?? 'none'`);
await evalx(`document.querySelector('.search-results a').click()`);
await sleep(800);
const searchLanded = await evalx(`location.pathname`).catch(() => 'EVAL-LOST-CONTEXT');
check('Search Enter/click navigates', searchHref === '/markets/gold' && searchLanded === '/markets/gold', 'href:' + searchHref + ' landed:' + searchLanded);

// 2. Time Machine: set a historical date, banner appears, context applies
await send('Page.navigate', { url: 'http://localhost:4173/economies' });
await sleep(1200);
const tmApply = await evalx(`(() => {
  document.querySelector('.time-trigger').click();
  return new Promise((r) => setTimeout(() => {
    const dlg = document.querySelector('dialog.time-dialog');
    if (!dlg?.open) return r('no-dialog');
    const date = dlg.querySelector('input[type=date]');
    const sel = dlg.querySelector('select');
    date.value = '2020-03-31'; date.dispatchEvent(new Event('input', { bubbles: true }));
    sel.value = 'then'; sel.dispatchEvent(new Event('change', { bubbles: true }));
    dlg.querySelector('form').requestSubmit();
    r('submitted');
  }, 300));
})()`);
await sleep(900);
const banner = await evalx(`(() => {
  const b = document.querySelector('.time-banner');
  return b ? b.textContent.slice(0, 60) : 'none';
})()`);
const urlHasCtx = await evalx(`location.search`);
check('Time Machine applies context', tmApply === 'submitted' && /31 Mar 2020/.test(banner) && /t=2020-03-31/.test(urlHasCtx), banner + ' | ' + urlHasCtx);
const historicalFiltering = await evalx(`document.documentElement.dataset.mode === 'then' && document.documentElement.dataset.historical === 'true'`);
check('Visible Then mode activates', historicalFiltering === true);
await evalx(`document.querySelector('.time-banner button').click()`);
await sleep(900);
const tmReset = await evalRetry(`location.search`);
check('Time Machine reset returns to reference', tmReset === '', JSON.stringify(tmReset));

// 3. Chronoscape ?event= deep link selects the event
await send('Page.navigate', { url: 'http://localhost:4173/world?event=covid-crash' });
const deepLink = await evalRetry(`document.querySelector('.event-inspector h2')?.textContent`);
check('Chronoscape ?event= deep link', /pandemic stop/i.test(deepLink ?? ''), deepLink);

// 4. Explain panel depth switching changes content
await send('Page.navigate', { url: 'http://localhost:4173/' });
await sleep(1500);
const depthSwitch = await evalx(`(() => {
  document.querySelector('.explain-trigger').click();
  return new Promise((r) => setTimeout(() => {
    const dlg = document.querySelector('dialog.explain-dialog');
    if (!dlg?.open) return r('no-dialog');
    const simple = dlg.querySelector('.explain-body .lead')?.textContent.slice(0, 40);
    const buttons = dlg.querySelectorAll('.depth-selector button');
    buttons[2].click(); // Analyst
    setTimeout(() => {
      const analyst = dlg.querySelector('.explain-body .lead')?.textContent.slice(0, 40);
      buttons[0].click();
      setTimeout(() => {
        dlg.close();
        r(JSON.stringify({ changed: simple !== analyst, simple, analyst }));
      }, 250);
    }, 250);
  }, 350));
})()`);
const ds = JSON.parse(depthSwitch);
check('Explanation depth switch changes body', ds.changed === true, ds.simple + ' → ' + ds.analyst);

// 5. Explanation fallback: reference content renders with Copy and Retry actions
const fallback = await evalx(`(() => {
  document.querySelector('.explain-trigger').click();
  return new Promise((r) => setTimeout(() => {
    const dlg = document.querySelector('dialog.explain-dialog');
    if (!dlg?.open) return r(JSON.stringify({ open: false }));
    const body = dlg.querySelector('.explain-body')?.textContent?.trim() ?? '';
    const actions = [...dlg.querySelectorAll('.explain-actions .text-button')].map((b) => b.textContent.trim());
    const result = {
      open: true,
      bodyLength: body.length,
      reference: /reference/i.test(dlg.textContent ?? ''),
      copy: actions.some((label) => /Copy/i.test(label)),
      retry: actions.some((label) => /Retry/i.test(label)),
    };
    dlg.close();
    r(JSON.stringify(result));
  }, 500));
})()`);
const fb = JSON.parse(fallback);
check(
  'Explanation fallback renders content and recovery actions',
  fb.open && fb.bodyLength > 80 && fb.reference && fb.copy && fb.retry,
  JSON.stringify(fb),
);
check('No console/page errors during interactions', errors.length === 0, errors.slice(0, 3).join(' | ') || 'clean');

proc.kill();
console.log(failures === 0 ? '\nDEEP INTERACTION: ALL PASS' : '\nDEEP INTERACTION: ' + failures + ' FAILURES');
process.exit(failures ? 1 : 0);
