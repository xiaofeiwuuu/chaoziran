// TASK21：云南虫谷截图（B1 / B2 / B3 / 天宫 / 悬魂梯 / 地面外景 / 全层总览 / 迷雾）。
// OUT=/tmp/cg/shots/ U=http://127.0.0.1:8879/ node work/live/t18/t21_shots.mjs
import {ev, shot, go, sleep, done} from './cdp.mjs';
const U = process.env.U || 'http://127.0.0.1:8879/';
await go(U); await ev('localStorage.clear()');
const pick = async (lab, fog, name) => {
  await go(U + '?fog=' + fog, 5000);
  await ev(`(()=>{const f=L.floors.find(f=>f.label===${JSON.stringify(lab)});pickFloor(f.i);fitMode=true;fit();})()`); await sleep(1800); await shot(name);
};
console.log(await ev(`JSON.stringify({W:L.W,H:L.H,fl:L.floors.map(f=>[f.label,f.rooms,!!f.out,!!f.ib,f.zone||false])})`));
for (const l of ['B1', 'B2', 'B3', '天宫', '悬魂梯', '地面']) await pick(l, 0, 'chonggu_' + ({'天宫': 'palace', '悬魂梯': 'longstair', '地面': 'ground'}[l] || l) + '.png');
console.log(await ev(`JSON.stringify(Object.entries(baseImgs).map(([f,im])=>[L.floors[f].label,im.width,im.height]))`));
await pick('B2', 1, 'chonggu_B2_fog_me.png');
await go(U + '?view=all&fog=0', 6000); await shot('chonggu_overview.png');
await go(U + '?view=all&fog=1', 6000); await shot('chonggu_overview_fog.png');
// 帧耗时：单层 B2 连画 60 帧
await go(U + '?fog=1', 5000);
console.log('frame ms', await ev(`(()=>{const f=L.floors.find(f=>f.label==='B2');pickFloor(f.i);const t=performance.now();for(let i=0;i<60;i++){const raf=window.requestAnimationFrame;window.requestAnimationFrame=()=>0;draw(performance.now());window.requestAnimationFrame=raf;}return ((performance.now()-t)/60).toFixed(2);})()`));
done();
