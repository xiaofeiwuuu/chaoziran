import {spawn} from 'node:child_process'; import fs from 'node:fs';
const CH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', PORT = 9340 + Math.floor(Math.random() * 50);
export const OUT = process.env.OUT || '/tmp/t17/shots/';
const HL = process.env.HL || 'old';
const prof = '/tmp/t17/prof' + PORT; fs.rmSync(prof, {recursive: true, force: true});
const ch = spawn(CH, ['--headless=' + HL, '--remote-debugging-port=' + PORT, '--user-data-dir=' + prof, '--window-size=1600,1000', '--hide-scrollbars', '--no-first-run', 'about:blank'], {stdio: 'ignore'});
export const sleep = ms => new Promise(r => setTimeout(r, ms));
let tgt; for (let i = 0; i < 40 && !tgt; i++) { await sleep(300); try { tgt = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(t => t.type === 'page'); } catch (e) {} }
if (!tgt) { console.log('NO TARGET (headless=' + HL + ')'); ch.kill(); process.exit(3); }
const ws = new WebSocket(tgt.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map(); export const errs = [];
ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id) { pend.get(m.id)(m); pend.delete(m.id); } else if (m.method === 'Runtime.exceptionThrown') errs.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text); };
export const send = (method, params = {}) => new Promise(r => { pend.set(++id, m => r(m.result || m)); ws.send(JSON.stringify({id, method, params})); });
export const ev = async x => { const r = await send('Runtime.evaluate', {expression: x, returnByValue: true, awaitPromise: true}); if (r.exceptionDetails) throw new Error(x + ' => ' + JSON.stringify(r.exceptionDetails).slice(0, 400)); return r.result.value; };
export const shot = async (name, clip) => { const r = await send('Page.captureScreenshot', {format: 'png', ...(clip ? {clip: {...clip, scale: 1}} : {})}); fs.writeFileSync(OUT + name, Buffer.from(r.data, 'base64')); console.log('shot', name); };
export const size = async (w, h) => { await send('Emulation.setDeviceMetricsOverride', {width: w, height: h, deviceScaleFactor: 1, mobile: false}); await sleep(500); };
export const go = async (url, wait = 4000) => { await send('Page.navigate', {url}); await sleep(wait); };
export const click = async (x, y, wait = 700) => { for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', {type, x, y, button: type === 'mouseMoved' ? 'none' : 'left', clickCount: 1}); await sleep(wait); };
export const move = async (x, y) => { await send('Input.dispatchMouseEvent', {type: 'mouseMoved', x, y, button: 'none'}); await sleep(300); };
export const key = async k => { await send('Input.dispatchKeyEvent', {type: 'keyDown', key: k, text: k}); await send('Input.dispatchKeyEvent', {type: 'keyUp', key: k}); await sleep(600); };
export const rect = sel => ev(`(()=>{const e=document.querySelector(${JSON.stringify(sel)});if(!e)return null;e.scrollIntoView({block:'nearest'});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2,l:r.x,t:r.y,w:r.width,h:r.height}})()`);
export const clickSel = async sel => { const r = await rect(sel); if (!r) throw new Error('no ' + sel); await click(r.x, r.y); };
await send('Page.enable'); await send('Runtime.enable'); await size(1600, 1000);
export const ua = await ev('navigator.userAgent');
export const done = () => { console.log('JS errors:', errs.length, errs.slice(0, 3)); ws.close(); ch.kill(); };
