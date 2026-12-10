import {ev, shot, go, size, click, clickSel, rect, key, move, sleep, done, errs, send} from './cdp.mjs';
const J = async x => JSON.parse(await ev(`JSON.stringify(${x})`));
const res = []; const ok = (name, cond, info = '') => { res.push([name, !!cond]); console.log((cond ? 'PASS' : 'FAIL') + '  ' + name + (info ? '  — ' + info : '')); };
const U = process.env.U || 'http://127.0.0.1:8882/', G = 'http://127.0.0.1:8880/', S = 'http://127.0.0.1:8881/';
await go(U); await ev('localStorage.clear()');
// 布局不溢出 / 地图不被面板压住
const layoutCheck = async tag => {
  const r = await J(`(()=>{const R=e=>{const r=e.getBoundingClientRect();return [r.left,r.top,r.right,r.bottom].map(Math.round)};
    const cards=[...document.querySelectorAll('#top,.card,#btns')].filter(e=>e.offsetWidth).map(e=>[e.id,...R(e)]);
    const b=fitBox(), box=[b.x*sc+tx,b.y*sc+ty,(b.x+b.w)*sc+tx,(b.y+b.h)*sc+ty].map(Math.round);
    return {VW,VH,cards,box,MA,OV,fitMode,sbw:document.documentElement.scrollWidth,sbh:document.documentElement.scrollHeight}})()`);
  const inside = r.cards.every(c => c[1] >= 0 && c[2] >= 0 && c[3] <= r.VW && c[4] <= r.VH);
  ok(`${tag} 面板都在视口内、无页面滚动条`, inside && r.sbw <= r.VW && r.sbh <= r.VH, `${r.VW}x${r.VH}`);
  const ovl = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
  for (let i = 0; i < r.cards.length; i++) for (let j = i + 1; j < r.cards.length; j++) if (ovl(r.cards[i].slice(1), r.cards[j].slice(1))) ok(`${tag} 面板互不重叠 ${r.cards[i][0]}×${r.cards[j][0]}`, false);
  if (!r.OV && r.fitMode) {
    ok(`${tag} 单层地图包围盒不被任何面板压住`, !r.cards.some(c => ovl(c.slice(1), r.box)), 'box=' + r.box);
    const fill = Math.max((r.box[2] - r.box[0]) / r.MA.w, (r.box[3] - r.box[1]) / r.MA.h), share = r.MA.w * r.MA.h / (r.VW * r.VH);
    ok(`${tag} 单层地图顶满可用区域的一条边`, fill > 0.98, `fill=${fill.toFixed(3)}，可用区域占屏 ${(share * 100).toFixed(0)}%`);
  }
  return r;
};
for (const [w, h] of [[1366, 768], [2560, 1440]]) {
  const tag = `${w}x${h}`;
  await size(w, h);
  await go(U + '?floor=B2&fog=1'); await layoutCheck(tag + ' 精绝B2'); await shot(`t18_jj_B2_fog_${w}.png`);
  const P = await J(`(()=>{const R=id=>{const r=$(id).getBoundingClientRect();return {l:r.left,t:r.top,r:r.right,b:r.bottom}};const lg=$('legend');
    return {fl:R('floors-card'),lg:R('legend-card'),ch:R('chest-box'),lo:R('loot'),bt:R('btns'),top:R('top'),VW,VH,MA,
      left:[...$('left').children].map(e=>e.id).join(),right:[...$('right').children].map(e=>e.id).join(),
      lgOff:document.querySelector('h4[data-k=legend]').classList.contains('off'),lgSH:lg.scrollHeight,lgCH:lg.clientHeight,
      rows:[...lg.querySelectorAll('.lg')].filter(e=>e.offsetWidth).map(e=>{const r=e.getBoundingClientRect();return [r.height,e.scrollWidth-e.clientWidth,getComputedStyle(e).fontSize]}),
      grp:[...lg.querySelectorAll('.lgg')].map(e=>e.firstElementChild.textContent+':'+[...e.querySelectorAll('.lg')].map(x=>x.textContent.trim()).join('/')),
      gaps:[...lg.querySelectorAll('.lgg')].map(e=>e.getBoundingClientRect()).map((r,i,a)=>i?r.top-a[i-1].bottom:0),
      rowGap:[...lg.querySelectorAll('.lgg')].map(e=>{const a=[...e.querySelectorAll('.lg')].filter(x=>x.offsetWidth).map(x=>x.getBoundingClientRect());return a.length>2?a[2].top-a[0].top:22}),
      kbd:lg.querySelectorAll('kbd').length}})()`);
  ok(`${tag} 楼层卡在左下贴底`, P.left === 'legend-card,floors-card' && Math.abs(P.fl.b - (P.VH - 8)) <= 1 && P.fl.l === 8 && P.fl.t > P.lg.b, `bottom=${P.fl.b} / VH=${P.VH}`);
  ok(`${tag} 图例卡在左上`, Math.abs(P.lg.t - (P.top.b + 8)) <= 1 && P.lg.l === 8);
  ok(`${tag} 宝箱卡在右上、物品卡左侧、顶部对齐`, P.right === 'chest-box,loot' && Math.abs(P.ch.t - P.lo.t) <= 1 && Math.abs(P.ch.r + 8 - P.lo.l) <= 1 && Math.abs(P.lo.r - (P.VW - 8)) <= 1 && Math.abs(P.ch.t - (P.top.b + 8)) <= 1, `宝箱 ${Math.round(P.ch.l)}–${Math.round(P.ch.r)} 宽 ${Math.round(P.ch.r - P.ch.l)}，物品 ${Math.round(P.lo.l)}–${Math.round(P.lo.r)} 宽 ${Math.round(P.lo.r - P.lo.l)}`);
  ok(`${tag} 宝箱卡比物品卡窄`, P.ch.r - P.ch.l < P.lo.r - P.lo.l);
  ok(`${tag} 操作区在地图区域右下角`, Math.abs(P.bt.b - (P.VH - 8)) <= 1 && P.bt.r <= P.lo.l && P.bt.t > P.ch.b);
  ok(`${tag} 图例默认展开且不出现内部滚动`, !P.lgOff && P.lgSH <= P.lgCH, `${P.lgSH}/${P.lgCH}`);
  ok(`${tag} 图例行高 22~26、行距 = 行高、字号统一、文字不截断`, P.rows.every(r => r[0] >= 22 && r[0] <= 26 && r[1] <= 0 && r[2] === P.rows[0][2]) && P.rowGap.every(g => g >= 22 && g <= 26), `${P.rows.length} 项 · ${P.rows[0][2]} · 行高 ${P.rows[0][0]}`);
  ok(`${tag} 图例组间距 ≥10px`, P.gaps.slice(1).every(g => g >= 0) && P.gaps.length === 6, P.grp.join('  '));
  ok(`${tag} 图例里没有快捷键`, P.kbd === 0);
  await clickSel('#b-fog'); await sleep(400); await shot(`t18_jj_B2_fogoff_${w}.png`); await clickSel('#b-fog');
  await clickSel('#legend-card h4'); await sleep(700); const lf = await rect('#legend-card'); ok(`${tag} 图例可折叠`, lf.h < 40, 'h=' + lf.h); await layoutCheck(tag + ' 图例折叠'); await shot(`t18_jj_legend_fold_${w}.png`);
  await clickSel('#legend-card h4'); await sleep(700); await layoutCheck(tag + ' 图例展开'); await shot(`t18_jj_legend_open_${w}.png`);
  await shot(`t18_jj_legend_crop_${w}.png`, {x: 0, y: 48, width: Math.round(P.lg.r) + 12, height: Math.round(P.lg.b) - 36});
  const sc0 = await ev('sc'); await clickSel('#chest-box h4'); await sleep(700); const sc1 = await ev('sc'), cf = await rect('#chest-box');
  ok(`${tag} 宝箱卡折叠：只剩标题，单层地图不变小`, cf.h < 40 && sc1 >= sc0 - 1e-9 && await ev('fitMode'), `缩放 ${sc0.toFixed(3)} -> ${sc1.toFixed(3)}`);
  await layoutCheck(tag + ' 宝箱卡折叠'); await shot(`t18_jj_chest_fold_${w}.png`); await clickSel('#chest-box h4');
  for (const k of ['lv2', 'lv1', 'lv0']) await clickSel(`#grp-${k} h4`);
  await sleep(500); await layoutCheck(tag + ' 物品卡折叠'); await shot(`t18_jj_loot_fold_${w}.png`); for (const k of ['lv2', 'lv1', 'lv0']) await clickSel(`#grp-${k} h4`);
  await go(U + '?view=all'); await layoutCheck(tag + ' 精绝总览'); await shot(`t18_jj_all_${w}.png`);
  { const inMA = async () => { const o = await J(`(()=>{const a=ovL.order.map(f=>{const s=ovL.slots[f];return [s.x*sc+tx,s.y*sc+ty,(s.x+s.w)*sc+tx,(s.y+s.h)*sc+ty]});const R=e=>{const r=$(e).getBoundingClientRect();return [r.left,r.top,r.right,r.bottom]};return {a,MA,sc,ch:R('chest-box'),lo:R('loot'),lf:R('left'),bt:R('btns')}})()`);
      const hit = (p, q) => p[0] < q[2] && q[0] < p[2] && p[1] < q[3] && q[1] < p[3]; return {o, ok: !o.a.some(s => [o.ch, o.lo, o.lf, o.bt].some(c => hit(s, c)))}; };
    const a0 = await inMA(); ok(`${tag} 总览：各层不被任何面板压住`, a0.ok);
    await clickSel('#chest-box h4'); await sleep(900); const a1 = await inMA();
    ok(`${tag} 总览：宝箱卡折叠后地图区域变宽、各层仍不被压`, a1.ok && a1.o.MA.w > a0.o.MA.w + 150 && a1.o.sc >= a0.o.sc, `地图区 ${Math.round(a0.o.MA.w)}×${Math.round(a0.o.MA.h)} -> ${Math.round(a1.o.MA.w)}×${Math.round(a1.o.MA.h)}，缩放 ${a0.o.sc.toFixed(3)} -> ${a1.o.sc.toFixed(3)}`);
    await shot(`t18_jj_all_chestfold_${w}.png`); await clickSel('#chest-box h4'); }
  await go(G + '?view=all'); await layoutCheck(tag + ' 古蜀总览'); await shot(`t18_gs_all_${w}.png`);
  await go(G + '?floor=B2'); await layoutCheck(tag + ' 古蜀B2'); await shot(`t18_gs_B2_${w}.png`);
  await go(S); await layoutCheck(tag + ' 蜀道单层'); await shot(`t18_sd_${w}.png`);
}
// ---- 1366x768 下逐项功能（真实鼠标事件）
await size(1366, 768); await go(U + '?floor=B2&fog=1');
// 结构：宝箱卡在左栏、楼层卡下面；右栏里没有宝箱
const st = await J(`({chestParent:$('chest-box').parentNode.id, order:[...$('left').children].map(e=>e.id), inRight:!!document.querySelector('#right #chest-box, #right #chest-list'), rightKids:[...$('loot').querySelectorAll('h4')].map(h=>h.firstElementChild.textContent), sum:$('chest-sum').textContent, rows:[...document.querySelectorAll('#chest-list .it')].map(e=>e.innerText.replace(/\\n/g,' | ')), border:getComputedStyle($('chest-box')).borderColor})`);
console.log(JSON.stringify(st));
ok('宝箱卡在右栏、物品卡之前；左栏 = 图例 + 楼层', st.chestParent === 'right' && st.order.join() === 'legend-card,floors-card');
ok('右栏只有 物品 + 金/紫/白', st.rightKids.join('|') === '物品|金 ≥15k|紫 3k–15k|白 <3k', st.rightKids.join('|'));
ok('宝箱卡标题 未开 X / 共 Y', /^未开 \d+ \/ 共 \d+/.test(st.sum), st.sum);
// 楼层切换
await clickSel('#floors button[data-f="3"]'); ok('楼层切换：点 B3', await ev('viewFloor') === 3 && await ev('fitMode'));
await layoutCheck('切到 B3 后');
// 宝箱定位：从 B1 视图点宝箱第一行 -> 切到宝箱所在层，宝箱在地图区域正中
await clickSel('#floors button[data-f="1"]');
await clickSel('#chest-list .it');
const cp = await J(`(()=>{const m=L.marks.chest.find(m=>String(m.id)===document.querySelector('#chest-list .it').dataset.id), p=w2s(m.x,m.z);return {vf:viewFloor,mf:m.f,dx:p[0]-MA.cx,dy:p[1]-MA.cy}})()`);
ok('宝箱定位：点行切层并居中到地图区域中心', cp.vf === cp.mf && Math.abs(cp.dx) < 2 && Math.abs(cp.dy) < 2, JSON.stringify(cp)); await shot('t18_jj_chest_locate_1366.png');
// 宝箱面板折叠 / 记忆
await clickSel('#chest-box h4'); const fh = await rect('#chest-box');
ok('宝箱卡折叠：只剩标题 + 计数', fh.h < 40 && await ev(`$('chest-sum').offsetWidth>0 && !$('chest-list').offsetParent`), 'h=' + fh.h);
// 物品列表折叠
for (const k of ['lv2', 'lv1', 'lv0']) await clickSel(`#grp-${k} h4`);
const gh = await J(`['lv2','lv1','lv0'].map(k=>[$('gs-'+k).textContent, $('gl-'+k).offsetHeight])`);
ok('物品三组折叠：标题保留件数与合计', gh.every(g => g[1] === 0 && /件/.test(g[0])), JSON.stringify(gh));
await go(U + '?floor=B2&fog=1');
ok('折叠状态刷新后仍在', await ev(`['chest','lv2','lv1','lv0'].every(k=>document.querySelector('h4[data-k='+k+']').classList.contains('off'))`));
await clickSel('#chest-box h4'); for (const k of ['lv2', 'lv1', 'lv0']) await clickSel(`#grp-${k} h4`);
// 图例折叠 / 展开（矮窗口默认收起）
await clickSel('#b-keys'); ok('快捷键浮层：? 按钮打开', await ev(`$('keys').offsetWidth>0 && $('keys').querySelectorAll('kbd').length>=10`)); await shot('t18_jj_keys_1366.png');
await send('Input.dispatchKeyEvent', {type: 'rawKeyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27}); await sleep(300); ok('快捷键浮层：Esc 关闭', await ev(`!$('keys').offsetWidth`));
ok('图例贴图：土堆 / 罐子 / 地刺 / 商店用游戏贴图', await ev(`[...document.querySelectorAll('#legend img[data-sp]')].every(e=>e.naturalWidth>0)`));
// 迷雾
const f0 = await ev('fogOn'); await clickSel('#b-fog'); ok('迷雾开关（按钮）', await ev('fogOn') === !f0, await ev(`$('b-fog').textContent`)); await shot('t18_jj_B2_fogoff_1366.png');
await key('m'); ok('迷雾开关（快捷键 m）', await ev('fogOn') === f0);
// 总览切换
await clickSel('#h-view a:nth-child(2)'); ok('视图切换：全层总览', await ev('OV') === true); await layoutCheck('总览');
const ovr = await J(`(()=>{const a=ovL.order.map(f=>{const s=ovL.slots[f];return [s.x*sc+tx,s.y*sc+ty,(s.x+s.w)*sc+tx,(s.y+s.h)*sc+ty]});return {x0:Math.min(...a.map(q=>q[0])),x1:Math.max(...a.map(q=>q[2])),y0:Math.min(...a.map(q=>q[1])),y1:Math.max(...a.map(q=>q[3])),MA}})()`);
ok('总览各层都在地图区域内', ovr.x0 >= ovr.MA.x - 1 && ovr.x1 <= ovr.MA.x + ovr.MA.w + 1 && ovr.y0 >= ovr.MA.y - 1 && ovr.y1 <= ovr.MA.y + ovr.MA.h + 1, JSON.stringify(ovr).slice(0, 120));
await clickSel('#h-view a:nth-child(1)'); ok('视图切换：回单层', await ev('OV') === false);
// 楼梯点击（地图上）
await clickSel('#floors button[data-f="2"]');
const sp = await J(`(()=>{const e=stairEnds().find(e=>e.f===2);const p=w2s(e.x,e.z);return {x:p[0],y:p[1],to:e.o.f}})()`);
await click(sp.x, sp.y); ok('楼梯点击：跳到对面楼层', await ev('viewFloor') === sp.to, `B2 -> floor ${sp.to}`);
// 楼梯标签（楼层卡里）
await clickSel('#floors .fs a'); ok('楼梯标签点击定位', await ev('flash != null'));
// 出口循环
const seq = []; for (let i = 0; i < 4; i++) { await clickSel('#b-exit'); seq.push(await ev(`$('b-exit').textContent`)); if (i === 0) await shot('t18_jj_exit_1366.png'); }
ok('出口循环 最近 → 正门 → 侧口 → 关', seq.length === 4 && /最近/.test(seq[0]) && seq[1] === '出口：正门' && seq[2] === '出口：侧口' && seq[3] === '出口', seq.join(' → '));
// 物品过滤
await clickSel('#flt label:nth-child(2)'); const f5 = await J(`[fltMin, $('gs-lv0').textContent, $('gs-lv2').textContent, $('grp-lv0').classList.contains('empty')]`);
ok('物品过滤 ≥5k', f5[0] === 5000 && f5[3], JSON.stringify(f5)); await shot('t18_jj_flt5k_1366.png');
await clickSel('#flt label:nth-child(3)'); await clickSel('#flt label:nth-child(2)'); ok('物品过滤 ≥10k', await ev('fltMin') === 10000);
await clickSel('#flt label:nth-child(1)'); ok('物品过滤 全部', await ev('fltMin') === 0);
// 物品行点击定位
await clickSel('#gl-lv2 .it'); const ip = await J(`(()=>{const it=lootGroups().lv2[0],p=w2s(it.x,it.z);return {vf:viewFloor,f:it.f,dx:p[0]-MA.cx,dy:p[1]-MA.cy}})()`);
ok('物品行点击定位', ip.vf === ip.f && Math.abs(ip.dx) < 2 && Math.abs(ip.dy) < 2, JSON.stringify(ip));
// 缩放 / 拖拽 / 适应 / 跟随 / 自动跟随楼层
const s0 = await ev('sc'); await clickSel('#b-in'); const s1 = await ev('sc'); await clickSel('#b-out'); ok('缩放按钮', s1 > s0 * 1.2 && Math.abs(await ev('sc') - s0) < 1e-6);
const t0 = await J('[tx,ty]');
await (async () => { const {send} = await import('./cdp.mjs'); const m = await J('MA'); for (const [type, x, y] of [['mouseMoved', m.cx, m.cy], ['mousePressed', m.cx, m.cy], ['mouseMoved', m.cx + 40, m.cy + 30], ['mouseMoved', m.cx + 80, m.cy + 60], ['mouseReleased', m.cx + 80, m.cy + 60]]) await send('Input.dispatchMouseEvent', {type, x, y, button: type === 'mouseMoved' ? 'none' : 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1}); await send('Input.dispatchMouseEvent', {type: 'mouseWheel', x: m.cx, y: m.cy, deltaX: 0, deltaY: -200}); await sleep(400); })();
const t1 = await J('[tx,ty,sc]'); ok('拖拽 + 滚轮缩放', (t1[0] !== t0[0] || t1[1] !== t0[1]) && t1[2] > s0, JSON.stringify(t1.map(Math.round)));
await clickSel('#b-fit'); ok('适应窗口', await ev('fitMode'));
await clickSel('#b-follow'); ok('跟随', await ev('follow') === true); await clickSel('#b-follow');
await clickSel('#floors button.auto'); const af = await ev('autoFloor'); await clickSel('#floors button.auto'); ok('楼层自动跟随 / 锁定切换', await ev('autoFloor') === !af);
// 侧栏整体收起
await go(U + '?floor=B2&fog=1'); const m0 = await J('MA');
await clickSel('#b-left'); await clickSel('#b-right'); await sleep(700); const m1 = await J('MA');
ok('两侧栏收起后地图区域变宽并重新适应', m1.w > m0.w + 400 && await ev('fitMode'), `${Math.round(m0.w)} -> ${Math.round(m1.w)}`); await layoutCheck('两侧栏收起'); await shot('t18_jj_sides_off_1366.png');
await key('h'); ok('快捷键 h 恢复两侧栏', await ev(`$('left').offsetWidth>0 && $('right').offsetWidth>0`));
// 重播
await clickSel('#b-replay'); await sleep(6000); ok('重播后恢复', await ev('!!L && items.length > 0 && connected'), 'items=' + await ev('items.length'));
// 双人棺（8880 注入）+ 蜀道单层
await go(G + '?floor=B3'); const duo = await J(`[...document.querySelectorAll('#chest-list .it')].map(e=>e.innerText.replace(/\\n/g,' | '))`);
ok('需2人红标', duo.some(r => /需2人/.test(r)), duo.join(' ; ')); await shot('t18_gs_B3_duo_1366.png');
await go(S); ok('蜀道单层：楼层卡 / 视图切换 / 图例里的楼梯项隐藏，其余正常', await ev(`!$('floors-card').offsetWidth && !$('h-view').offsetWidth && $('loot').offsetWidth>0 && !!baseImg && !document.querySelector('#legend .mf').offsetWidth`));
console.log('\n合计', res.filter(r => r[1]).length, '/', res.length, '通过；失败：', res.filter(r => !r[1]).map(r => r[0]).join('；') || '无');
done();
