// 多步截图：node ovshot.mjs <url> <size> '<steps json>'
// step: {wait: ms} | {eval: "js"} | {shot: "out.png"} | {click: [x, y]} | {move: [x, y]} | {dbl: [x, y]} | {wheel: [x, y, deltaY]}
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
const [url, size, stepsJson] = process.argv.slice(2);
const [w, h] = size.split('x').map(Number), steps = JSON.parse(stepsJson);
const port = 9300 + Math.floor(Math.random() * 500);
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', ['--headless=new', `--remote-debugging-port=${port}`,
  `--user-data-dir=${mkdtempSync(tmpdir() + '/cdp-')}`, `--window-size=${w},${h}`, '--no-first-run', '--hide-scrollbars', 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws;
for (let i = 0; i < 50; i++) { try { const l = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); const p = l.find(t => t.type === 'page'); ws = new WebSocket(p.webSocketDebuggerUrl); break; } catch (e) { await sleep(100); } }
await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map(), errs = [];
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id && pend.has(d.id)) { pend.get(d.id)(d.result || d); pend.delete(d.id); }
  if (d.method === 'Runtime.exceptionThrown') errs.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
  if (d.method === 'Runtime.consoleAPICalled' && d.params.type === 'error') errs.push('console.error: ' + d.params.args.map(a => a.value || a.description).join(' ')); };
const send = (method, params = {}) => new Promise(r => { pend.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
await send('Page.enable'); await send('Runtime.enable');
await send('Page.addScriptToEvaluateOnNewDocument', { source: `(() => { const P = window.__perf = {frames: []}; const raf = window.requestAnimationFrame;
  window.requestAnimationFrame = cb => raf(ts => { const t = performance.now(); cb(ts); P.frames.push(performance.now() - t); if (P.frames.length > 2000) P.frames.shift(); }); })()` });
await send('Page.navigate', { url });
const mouse = (type, x, y, extra = {}) => send('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseMoved' ? 0 : 1, clickCount: 1, ...extra });
for (const s of steps) {
  if (s.wait) await sleep(s.wait);
  if (s.eval) { const r = await send('Runtime.evaluate', { expression: s.eval, awaitPromise: true, returnByValue: true }); console.log(JSON.stringify(r.result ? r.result.value : r)); }
  if (s.move) await mouse('mouseMoved', ...s.move);
  if (s.click) { await mouse('mouseMoved', ...s.click); await mouse('mousePressed', ...s.click); await mouse('mouseReleased', ...s.click); }
  if (s.dbl) { for (const n of [1, 2]) { await mouse('mousePressed', ...s.dbl, { clickCount: n }); await mouse('mouseReleased', ...s.dbl, { clickCount: n }); } }
  if (s.wheel) await send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: s.wheel[0], y: s.wheel[1], deltaX: 0, deltaY: s.wheel[2] });
  if (s.shot) { const r = await send('Page.captureScreenshot', { format: 'png' }); writeFileSync(s.shot, Buffer.from(r.data, 'base64')); }
}
console.log('ERRORS ' + JSON.stringify(errs));
ws.close(); chrome.kill();
