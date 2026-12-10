// TASK20：昆仑截图（B2 / B3 / B2 迷雾 / 地面外景两张）。OUT=/tmp/t20/shots/ U=http://127.0.0.1:8879/ node work/live/t18/t20_shots.mjs
import {ev, shot, go, sleep, done, clickSel} from './cdp.mjs';
const U = process.env.U || 'http://127.0.0.1:8879/';
await go(U); await ev('localStorage.clear()');
await go(U + '?floor=B2&fog=0', 6000); await shot('kunlun_B2.png');
console.log(await ev(`JSON.stringify({marks:Object.fromEntries(Object.entries(L.marks).map(([k,v])=>[k,v.length])),fl:L.floors.map(f=>[f.label,f.rooms,!!f.out])})`));
await go(U + '?floor=B3&fog=0', 6000); await shot('kunlun_B3.png');
await go(U + '?floor=B2&fog=1', 6000); await shot('kunlun_B2_fog_me.png');
await go(U + '?floor=0&fog=0', 6000); await shot('kunlun_ground_ice.png');
await ev(`(()=>{outSel=1;renderFloors();})()`); await sleep(1500); await shot('kunlun_ground_icecave.png');
done();
