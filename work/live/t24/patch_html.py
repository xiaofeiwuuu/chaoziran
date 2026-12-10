# TASK24：物品标记 5 档（≥5k/10k/50k/100k）-> 三色（白 <3000 / 紫 3000~15000 / 金 >15000）
import re, sys
P = 'work/live/live_map_v2.html' if len(sys.argv) < 2 else sys.argv[1]
s = open(P, encoding='utf-8').read()
n = 0
def rep(a, b, cnt=1, rx=False):
    global s, n
    k = len(re.findall(a, s, flags=re.S)) if rx else s.count(a)
    assert k == cnt, (k, cnt, a[:70])
    s = re.sub(a, lambda m: b, s, flags=re.S) if rx else s.replace(a, b)
    n += 1

# 1 CSS
rep('/* 列表配色（只管右侧列表，和地图标记的档位 .t0~.t4 无关）：<3000 白 / 3000~15000 紫 / >15000 金 */',
    '/* 物品三色（地图标记 / 图例 / 筛选 / 右侧列表同一套）：<3000 白 / 3000~15000 紫 / >15000 金 */')
rep(r"\.t4\{color:#ffe45c.*?\.t0\{color:#b9c2cf\}\n", '', rx=True)
# 2 图例
rep(r'        <span class="lg" title="≥100,000：金菱形.*?<span>&lt;5k</span></span>\n', '''        <span class="lg" title="金：价值 >15,000（不含 15,000）。金菱形 + 脉冲圈"><b><s style="width:10px;height:10px;background:#ffcf40;border:2px solid #fff6c2;box-shadow:0 0 6px #ffcf40"></s></b><span style="color:#ffcf40">金 &gt;15,000</span></span>
        <span class="lg" title="紫：价值 3,000 ~ 15,000（两端都含）。紫菱形"><b><s style="width:8px;height:8px;background:#c792ff;border:1.5px solid #f1e4ff"></s></b><span style="color:#c792ff">紫 3,000–15,000</span></span>
        <span class="lg" title="白：价值 <3,000。白色小点，不写字，悬停看名字"><b><u style="width:7px;height:7px;background:#e6ebf2;border-radius:50%"></u></b><span style="color:#e6ebf2">白 &lt;3,000</span></span>
''', rx=True)
# 3 筛选
rep(r'    <div id="flt" title="[^"]*">.*?≥100k</label>\n', '''    <div id="flt" title="按颜色筛选，可多选（取并集）；地图标记和下面的列表一起筛">
      <label class="all"><input type="checkbox" data-c="" checked>全部</label>
      <label class="lv2"><input type="checkbox" data-c="lv2">金</label>
      <label class="lv1"><input type="checkbox" data-c="lv1">紫</label>
      <label class="lv0"><input type="checkbox" data-c="lv0">白</label>
''', rx=True)
# 4 常量 / 样式
rep(r"// 价值档位（筛选复选框.*?\n\];\nlet fltSel = new Set\(\), fltMin = 0;[^\n]*\n", '''// 物品只按颜色分三段（地图标记 / 图例 / 筛选 / 右侧列表同一套）：v < 3000 白(lv0)，3000 ≤ v ≤ 15000 紫(lv1)，v > 15000 金(lv2)
const LIST_TH = [3000, 15000];
const lvN = v => (v >= LIST_TH[0]) + (v > LIST_TH[1]);              // 15000 本身算紫色，严格大于才是金
const listLv = v => 'lv' + lvN(v);
const LV_CN = {lv2: '金', lv1: '紫', lv0: '白'};
// 每种颜色的标记样式，下标 = lvN。颜色是主要区分手段，尺寸只有轻微差异。r：白 = 圆点半径，紫 / 金 = 菱形半对角线（屏幕 px，fit 缩放下的基准值）
const TS = [
  {r: 4,  fill: '#e6ebf2'},
  {r: 10, fill: '#c792ff', ring: '#f1e4ff', lw: 2,   font: 12, wt: 600, col: '#d5acff', pulse: 0},
  {r: 13, fill: '#ffcf40', ring: '#fff6c2', lw: 2.5, font: 14, wt: 700, col: '#ffd95e', pulse: 12, pc: '255,207,64'},
];
let fltSel = new Set();               // 勾选的颜色（lv0 / lv1 / lv2）；空 = 全部。多选取并集
const passFlt = it => !fltSel.size || fltSel.has(listLv(it.v));
const fltCn = () => ['lv2', 'lv1', 'lv0'].filter(k => fltSel.has(k)).map(k => LV_CN[k]).join(' + ');
''', rx=True)
rep("const tier = v => { let t = 0; while (t < TH.length && v >= TH[t]) t++; return t; };\n", '')
rep("// 放大地图时标记略跟着变大，档位比例不变", "// 放大地图时标记略跟着变大，三色比例不变")
# 5 宝箱尺寸：比紫色物品标记略大
rep("markR(2) + 5) * (m.duo ? 1.35 : 1);", "markR(1) + 5) * (m.duo ? 1.35 : 1);   // 普通宝箱 ≈ 紫色物品标记略大一点；双人棺再 ×1.35")
# 6 避让 / 可见 / 命中
rep("tier(it.v) > 0) { const r = markR(tier(it.v)) + 4;", "lvN(it.v) > 0) { const r = markR(lvN(it.v)) + 4;")
rep("const visItem = it => it.st === 0 && it.v >= fltMin;", "const visItem = it => it.st === 0 && passFlt(it);")
rep("markR(tier(it.v)) + 4) && (!best", "markR(lvN(it.v)) + 4) && (!best")
# 7 绘制
rep("→ 普通物品（<5,000 灰点）→", "→ 白色物品（<3,000 小白点）→")
rep("→ 高价值物品（价值低的先画）→", "→ 紫 / 金物品（价值低的先画）→")
rep('''  for (const it of vis) {                          // <5000：最小灰点，不画文字
    if (tier(it.v) !== 0) continue;
    const [sx, sy] = w2s(it.x, it.z);
    ctx.fillStyle = '#8fa3b8';''', '''  for (const it of vis) {                          // 白（<3000）：小白点，不画文字（悬停看名字）
    if (lvN(it.v) !== 0) continue;
    const [sx, sy] = w2s(it.x, it.z);
    ctx.fillStyle = TS[0].fill;''')
rep(r"    const \[sx, sy\] = w2s\(it\.x, it\.z\), t = tier\(it\.v\), st = TS\[t\], r = markR\(t\);\n.*?    LB\.push\(\{txt: `\$\{it\.n\} \$\{fmt\(it\.v\)\}`[^\n]*\n", '''    const [sx, sy] = w2s(it.x, it.z), t = lvN(it.v), st = TS[t], r = markR(t);
    if (t === 0) continue;
    if (st.pulse) {           // 金：一圈脉冲
      ctx.lineWidth = 2; ctx.strokeStyle = `rgba(${st.pc},${0.85 - 0.7 * pulse})`;
      ctx.beginPath(); ctx.arc(sx, sy, r + 4 + pulse * st.pulse, 0, 6.283); ctx.stroke();
    }
    ctx.save();
    if (t === 2) { ctx.shadowColor = st.fill; ctx.shadowBlur = 12; }
    ctx.fillStyle = st.fill; ctx.strokeStyle = st.ring; ctx.lineWidth = st.lw;
    ctx.beginPath(); ctx.moveTo(sx, sy - r); ctx.lineTo(sx + r, sy); ctx.lineTo(sx, sy + r); ctx.lineTo(sx - r, sy); ctx.closePath();
    ctx.fill(); ctx.stroke();
    ctx.restore();
    LB.push({txt: `${it.n} ${fmt(it.v)}`, sx, sy, r, gap: 4, col: st.col, size: st.font, bold: st.wt, must: t === 2, pr: it.v});   // 金的名牌必画；紫的挤不下就让位（价值高的先占位）
''', rx=True)
# 8 演示物品：压在两条分界线上
rep("// 演示物品：在地图中央横排 5 个，各落一个档位，用来肉眼比对档位差距（这局真实物品没有 ≥50000 的）",
    "// 演示物品：在地图中央横排 6 个，正好压在两条分界线两侧（2,999 白 / 3,000 紫 / 15,000 紫 / 15,001 金 / 20,000 金 / 150,000 金）")
rep("demoItems = [3000, 5000, 12000, 60000, 150000].map((v, i) => (", "demoItems = [2999, 3000, 15000, 15001, 20000, 150000].map((v, i) => (")
rep("x: cx + (i - 2) * step, z: cz, st: 0, demo: true}));", "x: cx + (i - 2.5) * step, z: cz, st: 0, demo: true}));")
rep("step = L.W / L.S / 5.5;", "step = L.W / L.S / 7;")
# 9 列表
rep("// 物品：先过筛选（fltMin），再按", "// 物品：先过颜色筛选（fltSel），再按")
rep("if (it.v >= fltMin) { it._i = i;", "if (passFlt(it)) { it._i = i;")
rep("const shown = items.filter(i => i.v >= fltMin),", "const shown = items.filter(passFlt),")
rep("fltMin && items.length ? `筛选 ≥${fmt(fltMin)} · 全部地上", "fltSel.size && items.length ? `只看 ${fltCn()} · 全部地上")
rep("`<span class=\"dim\">没有 ≥${fmt(fltMin)} 的物品</span>`", "`<span class=\"dim\">没有${fltCn()}色物品</span>`")
rep("fltMin && items.some(i => listLv(i.v) === k) ? `这一档被上方筛选（≥${fmt(fltMin)}）滤掉了` : '这一档暂时没有物品'",
    "fltSel.size && !fltSel.has(k) && items.some(i => listLv(i.v) === k) ? `${LV_CN[k]}色被上方筛选（只看 ${fltCn()}）滤掉了` : `暂时没有${LV_CN[k]}色物品`")
# 10 筛选逻辑
rep("// 筛选：sel = 勾选的档位阈值数组；空数组 = 全部", "// 筛选：sel = 勾选的颜色数组（lv0 / lv1 / lv2）；空数组 = 全部。三种全勾 = 全部")
rep('''  fltSel = new Set(sel.filter(t => TH.includes(t)));
  fltMin = fltSel.size ? Math.min(...fltSel) : 0;
  for (const cb of document.querySelectorAll('#flt input')) { const t = +cb.dataset.t; cb.checked = t ? fltSel.has(t) : !fltSel.size;''',
'''  fltSel = new Set(sel.filter(t => LV_CN[t])); if (fltSel.size === 3) fltSel.clear();
  for (const cb of document.querySelectorAll('#flt input')) { const t = cb.dataset.c; cb.checked = t ? fltSel.has(t) : !fltSel.size;''')
rep('''  const t = +cb.dataset.t;
  if (!t) return setFilter([], cb.checked ? '' : '至少保留一项：未勾任何档位时显示全部');   // 点“全部”= 清空档位
  const sel = new Set(fltSel); if (cb.checked) sel.add(t); else sel.delete(t);            // 勾档位 = 自动取消“全部”
  setFilter([...sel], sel.size ? '' : '档位全部取消，已回落到“全部”');''',
'''  const t = cb.dataset.c;
  if (!t) return setFilter([], cb.checked ? '' : '至少保留一项：未勾任何颜色时显示全部');   // 点“全部”= 清空颜色
  const sel = new Set(fltSel); if (cb.checked) sel.add(t); else sel.delete(t);            // 勾颜色 = 自动取消“全部”
  setFilter([...sel], sel.size === 3 ? '三种颜色都勾了 = 全部' : sel.size ? '' : '颜色全部取消，已回落到“全部”');''')
# 11 URL
rep("?flt=10000,50000 初始勾选档位（all=全部；兼容旧的 1|2）；?demo=1 注入各档演示物品",
    "?flt=gold,purple,white（或 金,紫,白）初始勾选颜色（all=全部；旧的数字阈值 5000/10000… 已废弃，按“全部”处理）；?demo=1 注入压在分界线上的演示物品")
rep("setFilter((f || '').split(',').map(x => ({1: 5000, 2: 10000})[x] || +x || 0));",
    "setFilter((f || '').split(',').map(x => ({gold: 'lv2', purple: 'lv1', white: 'lv0', 金: 'lv2', 紫: 'lv1', 白: 'lv0'})[x.trim()] || x.trim()));")
open(P, 'w', encoding='utf-8').write(s)
print('ok', n, 'edits')
