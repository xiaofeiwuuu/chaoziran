// TASK23：傩面 x/3 计数 + 悬魂梯标记 + 疑似隐藏门。
// OUT=logs/ U=http://127.0.0.1:8879/ P=chonggu_t23_ node work/live/t23/t23_shots.mjs
import {ev, shot, go, sleep, done, move, clickSel} from '../t18/cdp.mjs';
const U = process.env.U || 'http://127.0.0.1:8879/', P = process.env.P || 'chonggu_t23_';
await go(U); await ev('localStorage.clear()');
await go(U + '?fog=0', 6000);
console.log(await ev(`JSON.stringify({space:L.spaceId,nuo:NUO&&{src:NUO.src,have:NUO.have,need:NUO.need,seen:NUO.seen,lamps:NUO.lamps,loop:NUO.loop},hid:[...hid],parked:[...parked],opened:[...opened],btn:$('b-pal').textContent,row:$('nuo-row').innerText,sum:$('chest-sum').innerText,sites:sites().map(s=>[s.id,s.t,siteLb(s),flLabel(s.f)])})`));
const pick = async (lab, name, zoom) => {
  await ev(`(()=>{const f=L.floors.find(f=>f.label===${JSON.stringify(lab)});autoFloor=false;pickFloor(f.i);fitMode=true;fit();${zoom || ''}})()`); await sleep(1500); await shot(P + name);
};
const hoverSite = async (cond, name) => {       // 鼠标挪到某个点位上，截悬停提示
  const q = await ev(`(()=>{const s=sites().find(s=>${cond});if(!s)return null;const p=w2s(s.x,s.z);return {x:p[0],y:p[1]}})()`);
  if (!q) { console.log('no site for', cond); return; }
  await move(q.x + 2, q.y + 2); await sleep(500); console.log('tip:', await ev(`$('tip').textContent`)); await shot(P + name);
};
await pick('B1', 'altar.png', `const p=palace();centerOn(p.mask.x,p.mask.z,1.3,p.mask.f);`);
await hoverSite(`s.t==='mask'`, 'altar_tip.png');
await pick('B2', 'hidden_door.png', `const s=sites().find(s=>s.hid);centerOn(s.x,s.z,0.62,s.f);`);
await hoverSite(`s.hid`, 'hidden_door_tip.png');
await pick('B2', 'B2.png');
await pick('悬魂梯', 'longstair.png');
await hoverSite(`s.t==='slamp'&&lampOn(s)`, 'longstair_lamp_tip.png');
await pick('B1', 'chest_list.png');
// 右栏宝箱卡单独裁一张
const r = await ev(`(()=>{const e=$('chest-box').getBoundingClientRect();return {x:e.x,y:e.y,width:e.width,height:e.height}})()`);
await shot(P + 'chest_card.png', r);
if (process.env.SIM) {
  // ---- 模拟：往前端塞假的 nuo 事件（这份抓包里没有傩面实体），只为看 1/3、3/3 的显示效果
  const c = await ev(`(()=>{const c=L.marks.chest.find(c=>c.duo)||L.marks.chest[0];return c.id})()`);
  const sim = (have) => `setNuo({need:3,src:'seen',seen:${have},have:${have},placed:0,mine:${Math.min(1, have)},held:${Math.max(0, have - 1)},ground:1,cab:0,lost:0,face:null,lamps:NUO.lamps,loop:NUO.loop,mapev:[0],items:[{id:1,st:'mine',from:${c},fromN:'虫谷巨椁'},{id:2,st:'ground',x:20,y:-200,z:-60,f:2}${have >= 3 ? ",{id:3,st:'held'},{id:4,st:'held'}" : ''}]});renderChests()`;
  await ev(sim(1)); await pick('B1', 'SIM_altar_1of3.png', `const p=palace();centerOn(p.mask.x,p.mask.z,1.3,p.mask.f);`);
  await ev(sim(3)); await sleep(800);
  console.log('full:', await ev(`JSON.stringify({btn:$('b-pal').textContent,cls:$('b-pal').className,pg:PG.on,txt:exTxt,route:pgRoute&&[pgRoute.d.toFixed(1),pgRoute.via.length]})`));
  await pick('B1', 'SIM_altar_3of3.png', `const p=palace();centerOn(p.mask.x,p.mask.z,1.3,p.mask.f);`);
  await ev(`autoFloor=true;manualUntil=0;if(myFloor!=null)showFloor(myFloor);fitMode=true;fit()`); await sleep(1200); await shot(P + 'SIM_full_route.png');
}
await go(U + '?view=all&fog=0', 6000); await shot(P + 'overview.png');
done();
