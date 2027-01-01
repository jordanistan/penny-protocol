// Developer tool: screenshot the office canvas, collect console errors and time frame(), in headless Chromium.
// Usage: node tools/office-shot.mjs <url> <out.png> [devicePixelRatio]
// Runs against a local instance only (e.g. python3 app.py with a temporary PENNY_DB). No dependencies.
import { spawn } from 'node:child_process';
import { writeFileSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const [url, out, dprArg] = process.argv.slice(2);
if (!url || !out) { console.error('usage: node tools/office-shot.mjs <url> <out.png> [dpr]'); process.exit(2); }
const dpr = Number(dprArg || 1), port = 9300 + Math.floor(Math.random() * 500);
const profile = mkdtempSync(join(tmpdir(), 'office-shot-'));
const chrome = spawn('chromium', ['--headless=new', '--disable-gpu', '--no-first-run', `--user-data-dir=${profile}`,
  `--remote-debugging-port=${port}`, 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let targets = [];
for (let i = 0; i < 50 && !targets.length; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch {} await sleep(200); }
const ws = new WebSocket(targets.find(t => t.type === 'page').webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0; const pending = {}, problems = [];
ws.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.id && pending[m.id]) { pending[m.id](m); delete pending[m.id]; }
  if (m.method === 'Runtime.exceptionThrown') problems.push('EXCEPTION: ' + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
  if (m.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(m.params.type)) problems.push('console.' + m.params.type + ': ' + m.params.args.map(a => a.value ?? a.description).join(' '));
  if (m.method === 'Log.entryAdded' && m.params.entry.level === 'error' && !/favicon/.test(m.params.entry.url || '')) problems.push('log: ' + m.params.entry.text);
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending[i] = r; ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async expr => (await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true })).result?.result?.value;
await send('Runtime.enable'); await send('Log.enable'); await send('Page.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 1100, deviceScaleFactor: dpr, mobile: false });
await send('Page.navigate', { url }); await sleep(5000);
// Give every employee a speech bubble so the busiest case is measured and shown.
await ev(`Object.values(agents).forEach((a,i)=>{a.bubble='Synthetic bubble for layout check '+i;a.bubbleUntil=performance.now()+60000;a.bubbleColor='#75e6ad'});'ok'`);
const timing = await ev(`(()=>{const n=300,ts=[];for(let i=0;i<n;i++){lastFrame=0;const t=performance.now();frame(t+i*34);ts.push(performance.now()-t)}
  ts.sort((a,b)=>a-b);return {frames:n,median_ms:+ts[n/2|0].toFixed(2),p95_ms:+ts[Math.floor(n*.95)].toFixed(2),canvas:[canvas.width,canvas.height]}})()`);
await ev(`Object.values(agents).forEach(a=>a.bubbleUntil=0);lastFrame=0;'ok'`); await sleep(600);
const rect = await ev(`(()=>{const r=document.getElementById('office').getBoundingClientRect();return {x:r.x+scrollX,y:r.y+scrollY,w:r.width,h:r.height}})()`);
const shot = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true, clip: { x: rect.x, y: rect.y, width: rect.w, height: rect.h, scale: 1 } });
writeFileSync(out, Buffer.from(shot.result.data, 'base64'));
console.log(JSON.stringify({ url, out, dpr, timing, problems }, null, 1));
ws.close(); chrome.kill(); process.exit(problems.length ? 1 : 0);
