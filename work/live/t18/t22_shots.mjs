// TASK22：虫谷机关点位（祭坛 / 面具台 / 八卦阵 / 传送点）+ 天宫按钮指路。
// OUT=logs/ U=http://127.0.0.1:8879/ node work/live/t18/t22_shots.mjs
import {ev, shot, go, sleep, done, clickSel, key} from './cdp.mjs';
const U = process.env.U || 'http://127.0.0.1:8879/';
await go(U); await ev('localStorage.clear()');
await go(U + '?fog=0', 5000);
console.log(await ev(`JSON.stringify({me:[myFloor!=null&&L.floors[myFloor].label,pos&&[pos.x,pos.y,pos.z]],sites:L.marks.site.map(s=>[s.n,s.t,L.floors[s.f].label,s.to&&(s.to.n||L.floors[s.to.f].label)]),pal:$('b-pal').style.display+'|'+$('b-pal').textContent,lg:$('lg-site').style.display,nuo:items.filter(i=>/傩面|面具/.test(i.n)).map(i=>[i.n,i.v,i.st,i.f])})`));
const pick = async (lab, name, zoom) => {
  await ev(`(()=>{const f=L.floors.find(f=>f.label===${JSON.stringify(lab)});autoFloor=false;pickFloor(f.i);fitMode=true;fit();${zoom || ''}})()`); await sleep(1500); await shot(name);
};
await pick('B1', 'chonggu_site_B1.png');
await pick('B1', 'chonggu_site_B1_altar.png', `const p=palace();centerOn(p.a.x,p.a.z,1.1,p.a.f);`);
await pick('B2', 'chonggu_site_B2.png');
await pick('B2', 'chonggu_site_B2_bagua.png', `const s=sites().find(s=>s.t==='bagua');centerOn(s.x,s.z,1.2,s.f);`);
await pick('天宫', 'chonggu_site_palace.png');
await pick('悬魂梯', 'chonggu_site_longstair.png');
// 天宫按钮：指路
await ev(`autoFloor=true;manualUntil=0;showFloor(myFloor)`); await sleep(500);
await clickSel('#b-pal'); await sleep(1500);
console.log('pal on:', await ev(`JSON.stringify({btn:$('b-pal').textContent,txt:exTxt,view:L.floors[viewFloor].label,route:pgRoute&&[pgRoute.d.toFixed(1),pgRoute.via.length]})`));
await shot('chonggu_site_palace_guide.png');
// 点虚线末端的标签 -> 跳到天宫层
const c = await ev(`(()=>{const c=siteChips.find(c=>c.m.t==='altar');return c&&{x:c.x+c.w/2,y:c.y+c.h/2}})()`);
console.log('chip', JSON.stringify(c));
if (c) { const {click} = await import('./cdp.mjs'); await click(c.x, c.y, 1200); console.log('after chip click view =', await ev(`L.floors[viewFloor].label`)); await shot('chonggu_site_chip_jump.png'); }
await key('t'); console.log('pal off:', await ev(`JSON.stringify({on:PG.on,txt:exTxt})`));
await key('x'); console.log('exit:', await ev(`JSON.stringify({on:EX.on,txt:exTxt,list:exitList().map(g=>g.n)})`)); await key('x'); await key('x'); await key('x'); await key('x');
// 图例点击定位
await clickSel('#lg-site .lgj[data-site="bagua"]'); await sleep(800); console.log('legend bagua -> view', await ev(`L.floors[viewFloor].label`));
await go(U + '?view=all&fog=0', 6000); await shot('chonggu_site_overview.png');
done();
