p = 'live_map_v2.html'; s = open(p).read()
def rep(a, b, n=1):
    global s
    assert s.count(a) == n, (s.count(a), a[:80])
    s = s.replace(a, b)
# ---------- CSS
rep(".it.gone .duo{background:#5a6270}",
""".it.gone .duo{background:#5a6270}
.duo.hd{background:none;border:1px dashed #8d96a5;color:#aab2bf;font-weight:600}
#nuo-row{margin:0 2px 6px;padding:5px 7px;border:1px solid #6b3f63;border-radius:6px;background:rgba(255,143,216,.07);font-size:12px;line-height:17px;cursor:pointer;white-space:normal}
#nuo-row b{color:#ff8fd8;font-size:13px}#nuo-row .sub{color:var(--dim);font-size:11px}
#nuo-row.full{border-color:#ff8fd8;animation:nuoblink 1s steps(2) infinite}
#btns button.full{border-color:#ff8fd8;color:#fff;background:#7a2d63;animation:nuoblink 1s steps(2) infinite}
@keyframes nuoblink{50%{box-shadow:0 0 0 2px #ff8fd8,0 0 14px #ff8fd8}}""")
# ---------- 图例
rep("""<span style="color:#b98cff">传送点</span></span>
""", """<span style="color:#b98cff">传送点</span></span>
        <span class="lg lgj" data-site="hid" title="疑似隐藏门：通往独立区域（悬魂梯）的传送门——游戏小地图不显示、嵌在一堵封死的门洞上。橙色虚线 + ? = 它贴着的那块堵门片。悬停看依据，点击定位"><b><u class="sg" style="border:2px dashed #ff9d4d;color:#ff9d4d">?</u></b><span style="color:#ff9d4d">疑似隐藏门</span></span>
        <span class="lg lgj" data-site="slamp" title="悬魂梯的石灯（七星灯）：亮 = 实心黄，灭 = 灰。点击定位"><b><u class="sg" style="border-color:#ffd27a;color:#ffd27a">灯</u></b><span style="color:#ffd27a">悬魂梯灯</span></span>
""")
rep("for (const e of lg.querySelectorAll('.lgj')) e.style.display = ss.some(q => e.dataset.site.split(',').includes(q.t)) ? '' : 'none';",
    "for (const e of lg.querySelectorAll('.lgj')) e.style.display = ss.some(q => siteIs(q, e.dataset.site.split(','))) ? '' : 'none';")
rep("const ts = types.split(','), list = sites().filter(s => ts.includes(s.t)); if (!list.length) return;",
    "const ts = types.split(','), list = sites().filter(s => siteIs(s, ts)); if (!list.length) return;")
# ---------- 右栏
rep('      <div id="chest-list"></div>', '      <div id="nuo-row" style="display:none"></div>\n      <div id="chest-list"></div>')
# ---------- 常量 / 文案
rep("""const TPC = '#b98cff', PGC = '#d9a6ff';""",
"""SITE.slamp = {c: '#ffd27a', g: '灯'};
const TPC = '#b98cff', PGC = '#d9a6ff', HIDC = '#ff9d4d';
const siteIs = (s, ts) => ts.includes(s.t) || (s.hid && ts.includes('hid'));
// 傩面进度（服务端 nuo 事件；旧服务端没有 = null）+ 被服务器移除的布局实体（隐藏门 / 没刷出的宝箱）+ 位置被停在场外的宝箱
let NUO = null, hid = new Set(), parked = new Set(), nuoFull = false;
const nuoNeed = m => (NUO && NUO.need) || (m && m.need) || 3;
const nuoTxt = () => !NUO || !NUO.src ? '未检测到傩面机制数据' : `${NUO.have}/${NUO.need}`;
const lampOn = m => !!(NUO && NUO.lamps && NUO.lamps[m.id]);
const siteGlyph = m => m.sub || (m.hid ? '?' : m.t === 'tp' && /入口/.test(m.n) ? '入' : m.t === 'tp' && /出口/.test(m.n) ? '出' : (SITE[m.t] || SITE.tp).g);
function setNuo(n) {
  NUO = n || null; const full = !!(NUO && NUO.src && NUO.have >= NUO.need);
  if (full && !nuoFull && palace() && !PG.on) {      // 集满：自动打开到祭台的指路（不抢镜头）
    PG.on = true; if (EX.on) { EX.on = false; EX.sel = EX.cur = null; exRoute = null; renderExitBtn(); }
  }
  nuoFull = full; pgBtn = null; renderPalBtn(); renderNuo();
}
function renderNuo() {
  const e = $('nuo-row'), p = palace(); if (!e) return;
  if (!p || !p.mask) { e.style.display = 'none'; return; }
  e.style.display = ''; e.classList.toggle('full', nuoFull);
  const need = nuoNeed(p.mask);
  if (!NUO || !NUO.src) { e.innerHTML = `<b>傩面 ?/${need}</b> <span class="sub">未检测到傩面机制数据（这份抓包 / 布局里没有傩面实体）</span>`; return; }
  const where = it => it.st === 'placed' ? '已放上面具台（按位置推断）' : it.st === 'mine' ? '在我手里' : it.st === 'held' ? '队友 / 别人拿着' : it.st === 'cab' ? '已入柜（不能再放）' : it.st === 'gone' ? '已消失（卖掉 / 带出）'
    : `地上 ${multi() && it.f != null ? flLabel(it.f) + ' ' : ''}${it.x != null ? `(${it.x.toFixed(0)}, ${it.z.toFixed(0)})` : ''}`;
  let h = `<b>傩面 ${NUO.have}/${NUO.need}</b>${nuoFull ? ' <b>✓ 集满，去祭台！</b>' : ''} <span class="sub">已放 ${NUO.placed} · 手里 ${NUO.mine + NUO.held} · 地上 ${NUO.ground}` + (NUO.cab ? ` · 入柜 ${NUO.cab}` : '') + `</span>`;
  if (!NUO.items.length) h += `<br><span class="sub">本局还没出现傩面实体（布局里有它的模板，开棺刷出来就会计数）。数量按实测口径（${NUO.need}）</span>`;
  NUO.items.forEach((it, i) => { h += `<br><span class="sub">#${i + 1} ${where(it)}${it.from != null ? ` · 出自「${it.fromN}」` : ''}</span>`; });
  if (NUO.face) h += `<br><span class="sub">面具台协议状态 FaceInstallation=${JSON.stringify(NUO.face)}</span>`;
  e.innerHTML = h; e.title = '傩面进度：已放上面具台 + 手里（含队友）的个数 / 需要的个数。地上的不算。点击 = 定位到祭坛面具台';
}""")
rep("const siteLb = m => m.t === 'mask' ? `${m.n} · 放傩面激活` :",
    "const siteLb = m => m.t === 'mask' ? `祭台 · 放 ${nuoNeed(m)} 个傩面开天宫（${nuoTxt()}）` : m.t === 'slamp' ? (lampOn(m) ? '灯·亮' : '灯·灭') : m.hid ? `${m.n} · 疑似隐藏门${hid.has(m.id) ? '（本局未现身）' : ''}` :")
rep("const chestState = (m, op) => op ? '已开' : m.duo ? `需${m.duo}人同时开启` : '未开';",
    "const chestState = (m, op, hd) => hd ? '隐藏 / 未刷出' : op ? '已开' : (m.duo ? `需${m.duo}人同时开启` : '未开') + (parked.has(m.id) ? '（待机关）' : '');")
# ---------- 天宫按钮
rep("  const t = p ? p.n + (PG.on ? '：指路中' : '') : '';\n  if (t !== pgBtn) { pgBtn = t; b.textContent = t; b.classList.toggle('pg', PG.on); }",
    "  const t = p ? p.n + (p.mask && NUO && NUO.src ? ` ${NUO.have}/${NUO.need}` : '') + (PG.on ? '：指路中' : nuoFull ? ' ✓' : '') : '';\n  if (t !== pgBtn) { pgBtn = t; b.textContent = t; b.classList.toggle('pg', PG.on); b.classList.toggle('full', nuoFull); }")
rep("""    : `去${p.n}：① ${g.n} ${where} 放傩面“${g.act || '激活'}”` + (p.mask ? ` ② 旁边的祭坛“${p.a.act || '传送'}”` : '') + `：${dist}`;""",
    """    : `去${p.n}：① ${g.n} ${where} 放 ${nuoNeed(g)} 个傩面“${g.act || '激活'}”` + (p.mask ? ` ② 旁边的祭坛“${p.a.act || '传送'}”` : '') + `：${dist}`;""")
rep("""    const nm = items.filter(i => i.n === '傩面');
    txt += ' ｜ 傩面：' + (!nm.length ?""", """    const nm = items.filter(i => i.n === '傩面');
    txt += ` ｜ 傩面 ${nuoTxt()}${nuoFull ? ' ✓ 集满' : ''}：` + (!nm.length ?""")
# ---------- 选路 / 宝箱
rep("    const op = opened.has(m.id); if (!op) closed++;", "    if (hid.has(m.id) && !opened.has(m.id)) continue;      // 隐藏 / 没刷出的：不指路\n    const op = opened.has(m.id); if (!op) closed++;")
rep("const [sx, sy] = w2s(m.x, m.z), op = opened.has(m.id), big = AR.big, R = chestR(m) * (op ? 0.8 : 1);",
    "const [sx, sy] = w2s(m.x, m.z), hd = hid.has(m.id) && !opened.has(m.id), op = opened.has(m.id) || hd, big = AR.big, R = chestR(m) * (op ? 0.8 : 1);")
rep("LB.push({txt: `${m.n || '宝箱'} · ${chestState(m, op)}`, sx, sy, r: R,", "LB.push({txt: `${m.n || '宝箱'} · ${chestState(m, op, hd)}`, sx, sy, r: R,")
rep("  for (const m of mk.chest) if (opened.has(m.id)) chestDisc(m);", "  for (const m of mk.chest) if (opened.has(m.id) || hid.has(m.id)) chestDisc(m);")
rep("  for (const m of mk.chest) if (!opened.has(m.id)) chestDisc(m);", "  for (const m of mk.chest) if (!opened.has(m.id) && !hid.has(m.id)) chestDisc(m);")
rep("map((m, i) => ({m, i, op: opened.has(m.id), q: chestDist(m, me)}))\n    .sort((a, b) => (a.op - b.op) ||",
    "map((m, i) => ({m, i, hd: hid.has(m.id) && !opened.has(m.id), op: opened.has(m.id) || hid.has(m.id), q: chestDist(m, me)}))\n    .sort((a, b) => (a.op - b.op) || (b.hd - a.hd) ||")
rep("  const rows = chestRows(), box = $('chest-list');\n", "  const rows = chestRows(), box = $('chest-list'); renderNuo();\n")
rep("$('chest-sum').innerHTML = `未开 <b>${rows.length - nOpen}</b> / 共 ${rows.length}` + (nDuo ? ` · 双人棺 ${nDuo}` : '');",
    "const nHid = rows.filter(r => r.hd).length;\n  $('chest-sum').innerHTML = `未开 <b>${rows.length - nOpen}</b> / 共 ${rows.length}` + (nHid ? ` · 隐藏 ${nHid}` : '') + (nDuo ? ` · 双人棺 ${nDuo}` : '') + (NUO && NUO.src ? ` · <span style=\"color:#ff8fd8\">傩面 ${NUO.have}/${NUO.need}</span>` : '');")
rep("  for (const {m, op, q} of rows) {", "  for (const {m, op, hd, q} of rows) {")
rep("    d.title = `${m.n || '宝箱'} · ${chestState(m, op)}` +", "    d.title = `${m.n || '宝箱'} · ${chestState(m, op, hd)}` + (hd ? '（开场被服务器移除：等机关触发才出现，或本局不刷）' : parked.has(m.id) ? '（实体位置被停在场外：疑似要先激活机关才现身）' : '') +")
rep("    if (op) { const v = document.createElement('span'); v.className = 'v'; v.textContent = '已开'; r.append(v); }",
    """    if (!op && parked.has(m.id)) { const t = document.createElement('span'); t.className = 'duo hd'; t.textContent = '待机关'; d.append(t); }
    const nf = NUO ? NUO.items.filter(it => it.from === m.id).length : 0;
    if (nf) { const t = document.createElement('span'); t.className = 'duo'; t.style.background = '#b0479a'; t.textContent = `出傩面×${nf}`; t.title = '这口棺材开出过傩面（按出现位置 / 时间推断）'; d.append(t); }
    if (op) { const v = document.createElement('span'); v.className = 'v'; v.textContent = hd ? '隐藏' : '已开'; r.append(v); }""")
rep("function setChest(c) { opened = new Set(c.opened); autoOpened = new Set(c.auto); dug = new Set(c.dug); renderChests(); }",
    "function setChest(c) { opened = new Set(c.opened); autoOpened = new Set(c.auto); dug = new Set(c.dug); hid = new Set(c.hid || []); parked = new Set(c.park || []); renderChests(); }")
rep("items = []; opened = new Set(); dug = new Set();", "items = []; opened = new Set(); dug = new Set(); hid = new Set(); parked = new Set(); NUO = null; nuoFull = false;")
rep("setItems(d.items || []); setChest(d.chest); setStat(d.stat);", "setItems(d.items || []); setChest(d.chest); setNuo(d.nuo); setStat(d.stat);")
rep("  on('chest', setChest);\n", "  on('chest', setChest);\n  on('nuo', setNuo);\n")
# ---------- 画点位
rep("""    const [sx, sy] = w2s(m.x, m.z), R = siteR(), S0 = SITE[m.t] || SITE.tp, tgt = m === pgT;
    if (m.to) {""", """    const lamp = m.t === 'slamp', lit = lamp && lampOn(m), away = m.hid && hid.has(m.id);
    const [sx, sy] = w2s(m.x, m.z), R = siteR() * (lamp ? 0.72 : 1), S0 = m.hid ? {c: HIDC} : lamp && !lit ? {c: '#8d96a5'} : SITE[m.t] || SITE.tp, tgt = m === pgT;
    if (m.wall) {                // 疑似隐藏门贴着的那块堵门片：橙色虚线 + ?（普通封墙是底图上的实线）
      const w = m.wall, t = w.yaw * Math.PI / 180, tx = Math.cos(t), tz = -Math.sin(t), h = w.h || 3.35;
      const [ax, ay] = w2s(w.x - tx * h, w.z - tz * h), [bx2, by2] = w2s(w.x + tx * h, w.z + tz * h), [wx, wy] = w2s(w.x, w.z);
      ctx.save(); ctx.lineCap = 'butt';
      ctx.strokeStyle = 'rgba(0,0,0,.75)'; ctx.lineWidth = 7; ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx2, by2); ctx.stroke();
      ctx.setLineDash([6, 5]); ctx.lineDashOffset = -(ts / 80) % 11; ctx.strokeStyle = HIDC; ctx.lineWidth = 3.5; ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx2, by2); ctx.stroke();
      ctx.restore();
      const qy = wy + (wy >= sy ? 13 : -13);
      ctx.fillStyle = 'rgba(8,12,14,.93)'; ctx.strokeStyle = HIDC; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(wx, qy, 8, 0, 6.283); ctx.fill(); ctx.stroke();
      ctx.fillStyle = HIDC; ctx.font = `800 12px ${FONT}`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText('?', wx, qy + 0.5);
    }
    if (m.t === 'mask' && nuoFull) {   // 傩面集满：面具台高亮闪烁
      const ph = (ts / 500) % 1, on = Math.floor(ts / 350) % 2;
      ctx.save(); ctx.strokeStyle = `rgba(255,143,216,${1 - ph})`; ctx.lineWidth = 4; ctx.beginPath(); ctx.arc(sx, sy, R * 1.2 + ph * 26, 0, 6.283); ctx.stroke();
      ctx.fillStyle = on ? 'rgba(255,143,216,.45)' : 'rgba(255,255,255,.18)'; ctx.beginPath(); ctx.arc(sx, sy, R * 1.55, 0, 6.283); ctx.fill(); ctx.restore();
    }
    if (m.to) {""")
rep("""    ctx.save(); if (m.t === 'altar' || m.t === 'mask') { ctx.shadowColor = S0.c; ctx.shadowBlur = 9; }
    ctx.fillStyle = 'rgba(8,12,14,.93)'; ctx.strokeStyle = S0.c; ctx.lineWidth = tgt ? 3.5 : 2.5; ctx.beginPath(); ctx.arc(sx, sy, R, 0, 6.283); ctx.fill(); ctx.stroke(); ctx.restore();
    ctx.fillStyle = S0.c; ctx.font = `700 ${Math.round(R * 1.05)}px ${FONT}`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(m.sub || S0.g, sx, sy + 1);
    LB.push({txt: siteLb(m), sx, sy, r: R, gap: 2, col: S0.c, size: 12, bold: true, must: m.t !== 'bagua' || m.sub !== '阳', pr: 1.9e9});""",
"""    ctx.save(); if (m.t === 'altar' || m.t === 'mask' || lit) { ctx.shadowColor = S0.c; ctx.shadowBlur = lit ? 14 : 9; }
    if (m.hid) ctx.setLineDash([5, 4]);
    ctx.fillStyle = lit ? 'rgba(92,66,8,.96)' : away ? 'rgba(8,12,14,.6)' : 'rgba(8,12,14,.93)'; ctx.strokeStyle = S0.c; ctx.lineWidth = tgt ? 3.5 : 2.5; ctx.beginPath(); ctx.arc(sx, sy, R, 0, 6.283); ctx.fill(); ctx.stroke(); ctx.restore();
    ctx.fillStyle = S0.c; ctx.font = `700 ${Math.round(R * 1.05)}px ${FONT}`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(siteGlyph(m), sx, sy + 1);
    LB.push({txt: siteLb(m), sx, sy, r: R, gap: 2, col: S0.c, size: lamp ? 11 : 12, bold: !lamp, must: !lamp && (m.t !== 'bagua' || m.sub !== '阳'), pr: lamp ? 1e9 : 1.9e9});""")
# ---------- 悬停
rep("""      txt = (q.sub ? `${q.n}（${q.sub}）` : q.n) + (q.act ? ` ·「${q.act}」` : '') + (q.tip ? ' · ' + q.tip : '') +""",
"""      txt = (q.sub ? `${q.n}（${q.sub}）` : q.n) + (q.act ? ` ·「${q.act}」` : '') + (q.tip ? ' · ' + q.tip : '') +
        (q.t === 'mask' ? ` · 进度 ${nuoTxt()}` + (NUO && NUO.src ? `（已放 ${NUO.placed} · 手里 ${NUO.mine + NUO.held} · 地上 ${NUO.ground}）` : '') : '') +
        (q.t === 'slamp' ? ` · 现在${lampOn(q) ? '亮着' : '灭着'}（协议 LightState）` + (NUO && NUO.loop && NUO.loop.includes(q.id) ? ' · 在本局 GhostLoopInfo 点名的灯里' : '') : '') +
        (q.hid ? ' · 【疑似隐藏门】依据：' + q.ev.map((e, i) => `${'①②③④'[i]}${e}`).join('；') + (hid.has(q.id) ? '；④本局开场服务器就把这扇门的实体移除了（LifeState=4），要等触发才现身——触发条件没实测，疑似地图事件“磁场异动，隐域显现”' : '；本局这扇门的实体在场') : '') +""")
rep("        (c ? '' : '')", "        (c ? '' : '')", 0)
rep("' · ' + (opened.has(c.id) ? (autoOpened.has(c.id) ? '已开（协议判定）' : '已开（手动）') : '未开') +",
    "' · ' + (opened.has(c.id) ? (autoOpened.has(c.id) ? '已开（协议判定）' : '已开（手动）') : hid.has(c.id) ? '隐藏 / 未刷出（开场被服务器移除：等机关触发才出现，或本局不刷）' : parked.has(c.id) ? '未开（实体位置被停在场外：疑似要先激活机关才现身）' : '未开') +")
open(p, 'w').write(s); print('ok')
