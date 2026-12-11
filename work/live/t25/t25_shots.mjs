// TASK25：宝箱生成点三态（已刷出 / 可能刷新点 / 本局没刷）+ 列表分段。
// OUT=logs/ U=http://127.0.0.1:8879/ P=chonggu_t25_ node work/live/t25/t25_shots.mjs
import {ev, shot, go, sleep, done, click, move} from '../t18/cdp.mjs';
const U = process.env.U || 'http://127.0.0.1:8879/', P = process.env.P || 'chonggu_t25_';
await go(U); await ev('localStorage.clear()'); await go(U + '?fog=0', 7000);
const J = x => ev(`JSON.stringify(${x})`);
console.log('state:', await J(`(()=>{const c=L.marks.chest,k=m=>!m.spawn?'布局箱':opened.has(m.id)?'已开':hid.has(m.id)?'被移除':noBox(m)?'没刷':unsure(m)?(inZone(m)?'刷新点(区域)':'刷新点'):byCount.has(m.id)?'按数量确认':'已刷出未开';const o={};for(const m of c){const s=k(m);o[s]=(o[s]||0)+1}return {space:L.spaceId,n:c.length,o,tot:boxTot,pend:boxPend,rn:Object.values(RN).reduce((a,n)=>(a[n]=(a[n]||0)+1,a),{}),sum:$('chest-sum').innerText,secs:[...document.querySelectorAll('#chest-list .sec')].map(e=>e.innerText),floors:L.floors.map(f=>f.label)}})()`));
const floor = async lab => { await ev(`(()=>{const f=L.floors.find(f=>f.label===${JSON.stringify(lab)});autoFloor=false;pickFloor(f.i);fitMode=true;fit()})()`); await sleep(1400); };
for (const lab of JSON.parse(await J(`L.floors.map(f=>f.label)`))) { await floor(lab); await shot(P + 'floor_' + lab + '.png'); }
// 宝箱最多的那层：放大到一个“已刷出 + 刷新点 + 没刷”都在的地方
const f = await ev(`(()=>{const c={};for(const m of L.marks.chest)if(!inZone(m))c[m.f]=(c[m.f]||0)+1;return L.floors.find(x=>x.i===+Object.keys(c).sort((a,b)=>c[b]-c[a])[0]).label})()`);
await floor(f);
const box = await ev(`(()=>{const e=$('chest-box').getBoundingClientRect();return {x:e.x-4,y:e.y-4,width:e.width+8,height:Math.min(e.height+8,1000-e.y)}})()`);
await shot(P + 'chest_list.png', box);
const lg = await ev(`(()=>{const h=document.querySelector('h4[data-k=legend]');if(h.classList.contains('off'))h.click();const e=[...document.querySelectorAll('#legend .lgg')].filter(g=>g.querySelector('i').textContent==='宝箱')[0].getBoundingClientRect();return {x:e.x-4,y:e.y-4,width:e.width+8,height:e.height+8}})()`);
await sleep(500); await shot(P + 'legend.png', await ev(`(()=>{const e=[...document.querySelectorAll('#legend .lgg')].filter(g=>g.querySelector('i').textContent==='宝箱')[0].getBoundingClientRect();return {x:e.x-4,y:e.y-4,width:e.width+8,height:e.height+8}})()`));
// 放大：找一个没刷的点，附近有已刷出的
const z = await ev(`(()=>{const nb=L.marks.chest.filter(m=>noBox(m)&&onFloor(m.f)),re=L.marks.chest.filter(m=>m.spawn&&real.has(m.id)&&onFloor(m.f));let b=null;for(const a of nb)for(const r of re){const d=Math.hypot(a.x-r.x,a.z-r.z);if(!b||d<b.d)b={d,a,r}}if(!b)return null;centerOn((b.a.x+b.r.x)/2,(b.a.z+b.r.z)/2,1.1,b.a.f);return {d:b.d,a:b.a.id,r:b.r.id}})()`);
console.log('zoom pair:', JSON.stringify(z)); await sleep(1300); await shot(P + 'zoom_states.png');
// 悬停提示 + 点击生成点（只定位、不改已开）
for (const kind of ['unsure', 'noBox']) {
  const t = await ev(`(()=>{const m=L.marks.chest.find(m=>${kind}(m)&&!inZone(m)&&onFloor(m.f));if(!m)return null;centerOn(m.x,m.z,1.1,m.f);return m.id})()`);
  if (t == null) { console.log(kind, '本层没有'); continue; }
  await sleep(900);
  const p = await ev(`(()=>{const m=L.marks.chest.find(m=>m.id===${t});const [x,y]=w2s(m.x,m.z);const r=$('cv').getBoundingClientRect();return {x:r.x+x,y:r.y+y}})()`);
  await move(p.x, p.y); const tip = await ev(`(document.getElementById('tip')||{}).innerText||''`);
  const before = await J(`[...opened]`); await click(p.x, p.y); const after = await J(`[...opened]`);
  console.log(kind, 'id', t, 'tip:', tip, '| 点击后 opened 变了吗:', before !== after);
}
await shot(P + 'hover_click.png');
// 回归：迷雾 / 总览 / 祭坛
console.log('reg:', await J(`{gates:(L.marks.gate||[]).length,sites:sites().length,chest:L.marks.chest.length,nuo:$('nuo-row').innerText,next:(document.getElementById('next')||{}).innerText}`));
await ev(`(()=>{const p=palace();if(!p||!p.mask)return;autoFloor=false;pickFloor(p.mask.f);centerOn(p.mask.x,p.mask.z,1.3,p.mask.f)})()`); await sleep(1300); await shot(P + 'reg_altar.png');
await go(U + '?fog=1', 6000); await shot(P + 'reg_fog.png');
await go(U + '?view=all&fog=0', 6000); await shot(P + 'reg_overview.png');
await go(U + 'v2?fog=0', 6000); await shot(P + 'reg_v2page.png');
done();
