/** Verifies the desktop-required gate below the 1023.5px threshold. */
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
ws.addEventListener('message', (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pend.has(m.id)) { pend.get(m.id)(m.result); pend.delete(m.id); }
});
const send = (method, params = {}) => new Promise((res) => { const i = ++id; pend.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
const evalx = async (e) => (await send('Runtime.evaluate', { expression: e, returnByValue: true })).result.value;

let failures = 0;
for (const w of [1024, 1023, 900, 375]) {
  await send('Emulation.setDeviceMetricsOverride', { width: w, height: 900, deviceScaleFactor: 1, mobile: w < 700 });
  await send('Page.navigate', { url: 'http://localhost:4173/' });
  await new Promise((r) => setTimeout(r, 1200));
  const gate = await evalx("!!document.querySelector('.desktop-gate') && document.body.classList.contains('otra-gated')");
  const mainHidden = await evalx("getComputedStyle(document.getElementById('main')).visibility === 'hidden'");
  const gateVisible = await evalx("(() => { const g = document.querySelector('.desktop-gate'); return g ? getComputedStyle(g).display !== 'none' : false; })()");
  const expectGate = w < 1024;
  const pass = gate === expectGate && mainHidden === expectGate && (expectGate ? gateVisible : true);
  if (!pass) failures++;
  console.log(`${w}px  gate:${gate}  contentHidden:${mainHidden}  gateVisible:${gateVisible}  ${pass ? 'PASS' : 'FAIL'}`);
}
proc.kill();
console.log(failures === 0 ? 'GATE CHECK: ALL PASS' : 'GATE CHECK: ' + failures + ' FAILURES');
process.exit(failures ? 1 : 0);
