// 无依赖的 Chrome 无头测量 / 截图工具（node>=22，自带 WebSocket）
// 用法: node cdp.mjs <url> [--wait ms] [--shot out.png] [--eval "js 表达式"]... [--size 1400x900] [--throttle N]
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
const a = process.argv.slice(2); const url = a[0];
const opt = (k, d) => { const i = a.indexOf(k); return i < 0 ? d : a[i + 1]; };
const evals = a.flatMap((v, i) => v === '--eval' ? [a[i + 1]] : []);
const [w, h] = opt('--size', '1400x900').split('x').map(Number);
const port = 9300 + Math.floor(Math.random() * 500);
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', ['--headless=new', `--remote-debugging-port=${port}`,
  `--user-data-dir=${mkdtempSync(tmpdir() + '/cdp-')}`, `--window-size=${w},${h}`, '--no-first-run', '--hide-scrollbars', 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws;
for (let i = 0; i < 50; i++) { try { const l = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); const p = l.find(t => t.type === 'page'); ws = new WebSocket(p.webSocketDebuggerUrl); break; } catch (e) { await sleep(100); } }
await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map();
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id && pend.has(d.id)) { pend.get(d.id)(d.result || d); pend.delete(d.id); } };
const send = (method, params = {}) => new Promise(r => { pend.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
const INSTR = `(() => {
  const P = window.__perf = {t0: performance.now(), imgs: [], ev: {}, frames: [], long: 0};
  const OI = window.Image;
  window.Image = function () { const im = new OI(); const t = performance.now();
    im.addEventListener('load', () => P.imgs.push({src: im.src.replace(location.origin, ''), ms: Math.round(performance.now() - t), at: Math.round(performance.now() - P.t0), w: im.naturalWidth, h: im.naturalHeight})); return im; };
  const OES = window.EventSource;
  window.EventSource = function (u) { const es = new OES(u); const add = es.addEventListener.bind(es);
    es.addEventListener = (n, fn) => add(n, e => { const t = performance.now(); fn(e); const d = performance.now() - t;
      const o = P.ev[n] = P.ev[n] || {n: 0, bytes: 0, ms: 0, first: Math.round(t - P.t0), max: 0}; o.n++; o.bytes += e.data.length; o.ms += d; o.max = Math.max(o.max, d); });
    return es; };
  const raf = window.requestAnimationFrame;
  window.requestAnimationFrame = cb => raf(ts => { const t = performance.now(); cb(ts); const d = performance.now() - t; P.frames.push(d); if (P.frames.length > 4000) P.frames.shift(); });
  new PerformanceObserver(l => { for (const e of l.getEntries()) P.long += e.duration; }).observe({entryTypes: ['longtask']});
})()`;
await send('Page.enable'); await send('Runtime.enable');
if (opt('--throttle')) await send('Emulation.setCPUThrottlingRate', { rate: +opt('--throttle') });
await send('Page.addScriptToEvaluateOnNewDocument', { source: INSTR });
await send('Page.navigate', { url });
await sleep(+opt('--wait', 4000));
const ev = async e => { const r = await send('Runtime.evaluate', { expression: e, awaitPromise: true, returnByValue: true }); return r.result ? r.result.value : r; };
for (const e of evals) console.log(JSON.stringify(await ev(e)));
if (opt('--shot')) { const r = await send('Page.captureScreenshot', { format: 'png' }); writeFileSync(opt('--shot'), Buffer.from(r.data, 'base64')); }
ws.close(); chrome.kill();
