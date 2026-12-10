// TASK24：物品三色（白 / 紫 / 金）标记 + 图例 + 颜色筛选 + 宝箱尺寸。
// OUT=logs/ U=http://127.0.0.1:8879/ P=chonggu_t24_ node work/live/t24/t24_shots.mjs
import {ev, shot, go, sleep, done, clickSel} from '../t18/cdp.mjs';
const U = process.env.U || 'http://127.0.0.1:8879/', P = process.env.P || 'chonggu_t24_';
await go(U); await ev('localStorage.clear()');
await go(U + '?fog=0', 6000);
const J = x => ev(`JSON.stringify(${x})`);
console.log('items by color:', await J(`(()=>{const c={};for(const i of items){const k=listLv(i.v)+(i.st?'_gone':'');c[k]=(c[k]||0)+1}return {n:items.length,c,floors:L.floors.map(f=>f.label)}})()`));
console.log('boundary:', await J(`[2999,3000,3001,14999,15000,15001,20000,150000].map(v=>v+':'+LV_CN[listLv(v)])`));
console.log('sizes:', await J(`{sc,white:markR(0),purple:markR(1),gold:markR(2),chest:chestR({}),duo:chestR({duo:2})}`));
console.log('legend:', await J(`[...document.querySelectorAll('#legend .lgg')].filter(g=>g.querySelector('i').textContent==='物品')[0].innerText`));
console.log('filter labels:', await J(`[...document.querySelectorAll('#flt label')].map(l=>l.innerText+':'+getComputedStyle(l).color)`));
const state = async tag => console.log(tag, await J(`{sel:[...fltSel],on:[...document.querySelectorAll('#flt label.on')].map(l=>l.innerText),map:(()=>{const c={};for(const i of items.filter(visItem))c[LV_CN[listLv(i.v)]]=(c[LV_CN[listLv(i.v)]]||0)+1;return c})(),sum:$('loot-sum').innerText,sum2:$('loot-sum2').innerText,grp:GRPS.map(k=>LV_CN[k]+'='+$('gl-'+k).querySelectorAll('.it').length),hint:$('flt-hint').textContent}`));
// 物品最多的那层
const fl = await ev(`(()=>{const c={};for(const i of items)if(!i.st)c[i.f]=(c[i.f]||0)+1;const f=+Object.keys(c).sort((a,b)=>c[b]-c[a])[0];autoFloor=false;pickFloor(f);fitMode=true;fit();return L.floors.find(x=>x.i===f).label})()`);
console.log('floor with most items:', fl); await sleep(1500);
await state('all   '); await shot(P + 'all.png');
const lg = await ev(`(()=>{const e=[...document.querySelectorAll('#legend .lgg')].filter(g=>g.querySelector('i').textContent==='物品')[0].getBoundingClientRect();return {x:e.x-4,y:e.y-4,width:e.width+8,height:e.height+8}})()`);
await shot(P + 'legend.png', lg);
for (const [k, name] of [['lv2', 'gold'], ['lv1', 'purple'], ['lv0', 'white']]) {
  await clickSel('#flt .all'); await clickSel('#flt .' + k); await sleep(700);
  await state('only ' + name); await shot(P + 'only_' + name + '.png');
}
await clickSel('#flt .lv2'); await sleep(500); await state('white+gold'); await shot(P + 'white_gold.png');
await clickSel('#flt .lv1'); await sleep(500); await state('all three ');
const fr = await ev(`(()=>{const e=$('flt').getBoundingClientRect();return {x:e.x-4,y:e.y-4,width:e.width+8,height:e.height+8}})()`);
await ev(`setFilter(['lv2','lv1'])`); await shot(P + 'filter_bar.png', fr); await ev(`setFilter([])`);
// 放大看：宝箱 vs 紫 / 金标记
await ev(`(()=>{const c=L.marks.chest.filter(c=>!c.duo&&onFloor(c.f)).map(c=>({c,d:Math.min(...items.filter(i=>!i.st&&i.f===c.f&&lvN(i.v)===1).map(i=>Math.hypot(i.x-c.x,i.z-c.z)),1e9)})).sort((a,b)=>a.d-b.d)[0];if(c)centerOn(c.c.x,c.c.z,0.6,c.c.f)})()`);
await sleep(1200); console.log('sizes zoom:', await J(`{sc,purple:markR(1),gold:markR(2),chest:chestR({}),duo:chestR({duo:2})}`)); await shot(P + 'chest_vs_purple.png');
// URL 参数
await go(U + '?fog=0&flt=gold', 5000); await state('url gold'); await go(U + '?fog=0&flt=10000', 5000); await state('url old10000');
// 演示：压在分界线上的 6 个
await go(U + '?fog=0&demo=1&flt=all', 6000); await sleep(800);
console.log('demo:', await J(`demoItems.map(i=>i.v+':'+LV_CN[listLv(i.v)]+':r'+markR(lvN(i.v)))`)); await shot(P + 'demo_boundary.png');
// 回归：各层 / 总览 / 迷雾 / 出口 / 祭坛 / 悬魂梯
await go(U + '?fog=0', 6000);
for (const lab of JSON.parse(await J(`L.floors.map(f=>f.label)`))) {
  await ev(`(()=>{const f=L.floors.find(f=>f.label===${JSON.stringify(lab)});autoFloor=false;pickFloor(f.i);fitMode=true;fit()})()`); await sleep(1300); await shot(P + 'reg_floor_' + lab + '.png');
}
console.log('reg:', await J(`{gates:(L.marks.gate||[]).length,sites:sites().length,chest:L.marks.chest.length,pal:$('b-pal')&&$('b-pal').textContent,nuo:$('nuo-row').innerText}`));
await ev(`(()=>{const p=palace();autoFloor=false;pickFloor(p.mask.f);centerOn(p.mask.x,p.mask.z,1.3,p.mask.f)})()`); await sleep(1300); await shot(P + 'reg_altar.png');
await go(U + '?fog=1', 6000); await shot(P + 'reg_fog.png');
await go(U + '?view=all&fog=0', 6000); await shot(P + 'reg_overview.png');
done();
