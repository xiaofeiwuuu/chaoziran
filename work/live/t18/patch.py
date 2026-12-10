import re,sys
p='/tmp/t18/cur.html'; s=open('/tmp/t18/orig.html',encoding='utf-8').read()
def rep(a,b,n=1):
    global s
    assert s.count(a)==n, (a[:60], s.count(a))
    s=s.replace(a,b)
# ---------- CSS
rep("--lw:clamp(236px,15vw,280px);--rw:clamp(264px,17vw,320px)", "--lw:clamp(240px,15vw,280px);--cw:clamp(208px,13vw,244px);--rw:clamp(264px,17vw,320px)")
rep("#left{left:var(--gap);width:var(--lw)}#right{right:var(--gap);width:var(--rw)}",
    "#left{left:var(--gap);width:var(--lw)}\n"
    "/* 右上：宝箱卡（窄）+ 物品卡（宽）并排、顶部对齐；宝箱卡下方留给操作区 */\n"
    "#right{right:var(--gap);flex-direction:row;align-items:flex-start;justify-content:flex-end}\n"
    "#right>.card{flex:none}#chest-box{width:var(--cw);max-height:calc(100% - 104px)}#loot{width:var(--rw)}")
rep("/* 左栏放不下时谁先让：图例先缩（内部滚动），其次楼层，宝箱卡最后 */\n#legend-card{flex-shrink:12}#floors-card{flex-shrink:2}#chest-box{flex-shrink:1}",
    "/* 左栏：图例在上、楼层卡贴底（margin-top:auto）；放不下时图例先缩（内部滚动），楼层卡最后 */\n#legend-card{flex-shrink:12}#floors-card{flex-shrink:1;margin-top:auto}")
rep("#h-near{font-size:12px;color:var(--gold);white-space:normal;margin:0 2px 6px;line-height:1.4}",
    "#h-near{font-size:12px;color:var(--gold);white-space:normal;margin:0 2px 6px;line-height:17px;height:34px;overflow:hidden;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2}")
rep("#chest-list .it .d{min-width:34px;text-align:right}", "#chest-list .it .d{min-width:34px;text-align:right}#chest-list .it.gone .d{display:none}")
i=s.index("/* 图例卡 */"); j=s.index("/* ---- 右侧：只放物品 ---- */")
s=s[:i]+"""/* 图例卡：按类别分组，每组 = 左侧组名 + 两列条目；行高 22、组间 11（5 + 分隔线 + 5），字号统一 12 */
#legend{font-size:12px;color:#c3cad6;padding:0 10px 8px}
#legend .lgg{display:grid;grid-template-columns:28px 1fr 1fr;column-gap:8px;align-items:center;padding:5px 0;border-top:1px solid var(--line)}
#legend .lgg:first-child{border-top:0;padding-top:2px}
#legend .lgg>i{grid-column:1;grid-row:1/span 3;align-self:start;font-style:normal;color:var(--dim);line-height:22px}
#legend .lg{display:flex;align-items:center;gap:6px;height:22px;min-width:0;white-space:nowrap}
#legend .lg b{flex:none;position:relative;width:20px;height:20px;display:flex;align-items:center;justify-content:center;font-weight:400}
#legend .lg s{display:block;transform:rotate(45deg);text-decoration:none;box-sizing:border-box}
#legend .lg u{display:block;text-decoration:none;box-sizing:border-box;background-position:center;background-size:contain;background-repeat:no-repeat}
#legend .lg img{max-width:20px;max-height:20px;filter:brightness(1.7) contrast(1.1)}#legend .lg img:not([src]){display:none}#legend .lg img[src]+u{display:none}
#legend .lg em{position:absolute;right:-2px;top:-2px;width:10px;height:10px;border-radius:50%;background:#e5484d;color:#fff;font:800 8px/10px -apple-system,sans-serif;text-align:center}
body:not(.multi) #legend .mf{display:none}
/* 快捷键浮层（顶部状态条右端的 ? 按钮，或按 ?） */
#keys{position:fixed;top:calc(var(--top) + var(--gap)*2);right:var(--gap);z-index:7;display:none;padding:10px 14px;font-size:12px;color:#c3cad6;
  grid-template-columns:auto auto;gap:6px 12px;align-items:center;box-shadow:0 6px 24px rgba(0,0,0,.6);background:rgba(12,15,21,.96)}
#keys.on{display:grid}#keys span{white-space:nowrap}
kbd{font:inherit;border:1px solid var(--line2);border-radius:4px;padding:0 5px;color:#e9edf3;background:var(--panel2);margin-right:2px}
"""+s[j:]
rep("#laywarn{position:fixed;top:calc(var(--top) + var(--gap)*2);left:50%;transform:translateX(-50%);z-index:50;display:none;max-width:min(70vw,calc(100vw - var(--lw) - var(--rw) - 60px))",
    "#laywarn{position:fixed;top:calc(var(--top) + var(--gap)*2);left:50%;transform:translateX(-50%);z-index:50;display:none;max-width:min(70vw,calc(100vw - var(--lw) - var(--rw) - var(--cw) - 60px))")
# ---------- DOM
rep('<button id="b-left" title="显示 / 隐藏左侧栏（楼层 · 宝箱 · 图例）。快捷键 h = 两侧一起">◧</button>\n    <button id="b-right" title="显示 / 隐藏右侧物品栏。快捷键 h = 两侧一起">◨</button>',
    '<button id="b-keys" title="快捷键一览（也可以按 ?）">?</button>\n    <button id="b-left" title="显示 / 隐藏左侧栏（图例 · 楼层）。快捷键 h = 两侧一起">◧</button>\n    <button id="b-right" title="显示 / 隐藏右侧栏（宝箱 · 物品）。快捷键 h = 两侧一起">◨</button>')
i=s.index('<aside id="left">'); j=s.index('<aside id="right">')
left=s[i:j]
m_fl=re.search(r'  <section id="floors-card".*?</section>\n', left, re.S).group(0)
m_ch=re.search(r'  <section id="chest-box".*?</section>\n', left, re.S).group(0)
IC='/icon/'
legend='''  <section id="legend-card" class="card">
    <h4 class="fold" data-k="legend" title="点击折叠 / 展开"><span>图例</span><span class="sum">地图标记</span></h4>
    <div id="legend" class="fbody">
      <div class="lgg"><i>宝箱</i>
        <span class="lg" title="金边圆盘 + 呼吸光圈"><b><u style="width:18px;height:18px;border-radius:50%;border:2px solid #ffcf40;background-color:rgba(58,42,6,.94);background-image:url(/icon/ui_icon_minimap2_baoxiang.png);box-shadow:0 0 5px #ffcf40"></u></b><span style="color:#ffcf40">未开</span></span>
        <span class="lg" title="灰边、变小，压在物品下面"><b><u style="width:16px;height:16px;border-radius:50%;border:1.5px solid #7d8695;background-color:rgba(28,31,38,.88);background-image:url(/icon/ui_icon_minimap2_baoxiang_opened.png);opacity:.8"></u></b><span>已开</span></span>
        <span class="lg" title="双人棺：需要两个人同时才能打开（红色角标 2）"><b><u style="width:18px;height:18px;border-radius:50%;border:2px solid #ffcf40;background-color:rgba(58,42,6,.94);background-image:url(/icon/ui_icon_pvpmap_box2.png)"></u><em>2</em></b><span style="color:#ffb347">双人棺</span></span>
      </div>
      <div class="lgg"><i>出口</i>
        <span class="lg" title="正门出口"><b><u style="width:17px;height:17px;border-radius:5px;border:2px solid #3ddc84;background-color:rgba(8,12,14,.92);background-image:url(/icon/ui_icon_minimap2_chukou.png)"></u></b><span style="color:#3ddc84">出口</span></span>
        <span class="lg" title="入口（地面一侧）"><b><u style="width:17px;height:17px;border-radius:5px;border:2px solid #c9a0ff;background-color:rgba(8,12,14,.92);background-image:url(/icon/ui_icon_minimap2_rukou.png)"></u></b><span style="color:#c9a0ff">入口</span></span>
        <span class="lg" title="侧口"><b><u style="width:17px;height:17px;border-radius:5px;border:2px solid #b7f04a;background-color:rgba(8,12,14,.92);background-image:url(/icon/ui_icon_minimap2_chukou.png)"></u></b><span style="color:#b7f04a">侧口</span></span>
      </div>
      <div class="lgg"><i>物品</i>
        <span class="lg" title="≥100,000：金菱形 + 双脉冲圈"><b><s style="width:13px;height:13px;background:#ffd700;border:2px solid #fff6c2;box-shadow:0 0 6px #ffd700"></s></b><span style="color:#ffe45c">≥100k</span></span>
        <span class="lg" title="≥50,000：粉菱形 + 脉冲圈"><b><s style="width:11px;height:11px;background:#ff4fa3;border:2px solid #fff"></s></b><span style="color:#ff7cba">≥50k</span></span>
        <span class="lg" title="≥10,000：黄菱形 + 红圈"><b><s style="width:9px;height:9px;background:#ffcf40;border:2px solid #e5484d"></s></b><span style="color:#ffcf40">≥10k</span></span>
        <span class="lg" title="≥5,000：橙色小菱形"><b><s style="width:7px;height:7px;background:#ff9a3c;border:1px solid #e3e8ef"></s></b><span style="color:#ff9a3c">≥5k</span></span>
        <span class="lg" title="<5,000：灰点，不写字，悬停看名字"><b><u style="width:6px;height:6px;background:#8fa3b8;border-radius:50%"></u></b><span>&lt;5k</span></span>
      </div>
      <div class="lgg"><i>机关</i>
        <span class="lg" title="连弩：自动转向瞄准，靠近会射箭"><b><u style="width:20px;height:20px;background-image:url(/icon/icon_lianlu.png)"></u></b><span style="color:#ff7b7b">连弩</span></span>
        <span class="lg" title="陷阱地刺"><b><img data-sp="trap" alt=""><u style="width:10px;height:10px;border-radius:50%;background:#d73232"></u></b><span>地刺</span></span>
        <span class="lg" title="其它机关 / 陷阱：菱形（橙 = 陷阱类，紫 = 其它），悬停看名字"><b><s style="width:10px;height:10px;background:#b48cff;border:1.5px solid #fff"></s></b><span>其它</span></span>
      </div>
      <div class="lgg"><i>其他</i>
        <span class="lg" title="土堆：挖过的变淡"><b><img data-sp="mound" alt=""><u style="width:10px;height:10px;border-radius:50%;background:#966e3c"></u></b><span>土堆</span></span>
        <span class="lg" title="杂物罐"><b><img data-sp="jar" alt=""><u style="width:10px;height:10px;border-radius:50%;background:#aaa"></u></b><span>罐子</span></span>
        <span class="lg" title="商店"><b><img data-sp="shop" alt=""><u style="width:10px;height:10px;border-radius:50%;background:#eb8c3c"></u></b><span>商店</span></span>
      </div>
      <div class="lgg"><i>导航</i>
        <span class="lg" title="我：颜色 = 坐标新鲜度（绿 / 黄 / 红）"><b><u style="width:12px;height:12px;background:#5aeb96;border-radius:50%;border:2px solid #04301a;box-shadow:0 0 0 1px #5aeb96"></u></b><span>我</span></span>
        <span class="lg" title="走过的轨迹：越旧越淡"><b><u style="width:18px;height:4px;border-radius:2px;background:rgba(80,220,160,.9)"></u></b><span>轨迹</span></span>
        <span class="lg mf" title="通往上一层的楼梯口（点击跳到对面）"><b><u style="width:15px;height:15px;border-radius:50%;border:2px solid #6cc5ff"></u></b><span style="color:#6cc5ff">↑ 上楼</span></span>
        <span class="lg mf" title="通往下一层的楼梯口（点击跳到对面）"><b><u style="width:15px;height:15px;border-radius:50%;border:2px solid #ffa94d"></u></b><span style="color:#ffa94d">↓ 下楼</span></span>
      </div>
    </div>
  </section>
'''
s=s[:i]+'<aside id="left">\n'+legend+m_fl+'</aside>\n'+s[j:]
rep('<aside id="right">\n', '<aside id="right">\n'+m_ch)
rep('<div id="tip"></div>', '''<div id="tip"></div>
<div id="keys" class="panel">
  <span><kbd>o</kbd>单层 / 全层总览</span><span><kbd>[</kbd><kbd>]</kbd>上 / 下一层</span>
  <span><kbd>x</kbd>出口指路</span><span><kbd>c</kbd>宝箱指路箭头</span>
  <span><kbd>m</kbd>迷雾</span><span><kbd>f</kbd>跟随</span>
  <span><kbd>空格</kbd>回到我</span><span><kbd>0</kbd>适应窗口</span>
  <span><kbd>h</kbd>收起 / 展开两侧栏</span><span><kbd>?</kbd>这张表</span>
</div>''')
# ---------- JS
rep("""  let l = 8, r = VW - 8;
  if (VW >= 900) {
    const a = $('left').getBoundingClientRect(), b = $('right').getBoundingClientRect();
    if (a.width) l = a.right + 8; if (b.width) r = b.left - 8;
  }
  const bb = $('btns').getBoundingClientRect(), bot = (bb.height ? bb.top : VH) - 8;
  const w = Math.max(160, r - l), h = Math.max(120, bot - top);
  MA = {x: l, y: top, w, h, cx: l + w / 2, cy: top + h / 2};
  const k = [l, top, w, h].map(Math.round).join(); if (k === maKey) return false; maKey = k; return true;""",
"""  let l = 8, r = VW - 8, c = null;
  if (VW >= 900) {
    const a = $('left').getBoundingClientRect(), b = $('loot').getBoundingClientRect(); c = $('chest-box').getBoundingClientRect();
    if (a.width) l = a.right + 8; if (b.width) r = b.left - 8;
  }
  const bb = $('btns').getBoundingClientRect(), bot = (bb.height ? bb.top : VH) - 8;
  let y = top, w = Math.max(160, r - l), h = Math.max(120, bot - top);
  // 宝箱卡只占右上角一块：两种避让方式里挑地图能画得更大的那种 —— A 让出宝箱卡整列（窄而高）/ B 从宝箱卡下沿开始（宽而矮；宝箱卡折叠后基本都是 B）。
  // 单层视图按这层包围盒的长宽比算能放多大，总览按面积算
  if (c && c.width) {
    const wA = Math.max(160, c.left - 8 - l), yB = c.bottom + 8, hB = Math.max(120, bot - yB);
    const fb = !OV && L ? fitBox() : null, score = (W, H) => fb && fb.w > 0 && fb.h > 0 ? Math.min(W / fb.w, H / fb.h) : W * H;
    if (score(wA, h) >= score(w, hB)) w = wA; else { y = yB; h = hB; }
  }
  MA = {x: l, y, w, h, cx: l + w / 2, cy: y + h / 2};
  const k = [l, y, w, h].map(Math.round).join(); if (k === maKey) return false; maKey = k; return true;""")
rep("function setNear(t) { if (t !== nearTxt) { nearTxt = t; $('h-near').textContent = t; $('h-near').style.display = t ? '' : 'none'; } }",
    "function setNear(t) { if (t !== nearTxt) { nearTxt = t; const e = $('h-near'); e.textContent = e.title = t || ''; e.style.display = t ? '' : 'none'; } }")
rep("  for (const k in lay.sprites) if (!sprites[k]) loadImg(lay.sprites[k].url, im => sprites[k] = im);",
    "  for (const k in lay.sprites) if (!sprites[k]) loadImg(lay.sprites[k].url, im => sprites[k] = im);\n"
    "  for (const e of document.querySelectorAll('#legend img[data-sp]')) { const sp = lay.sprites && lay.sprites[e.dataset.sp]; if (sp && e.getAttribute('src') !== sp.url) e.src = sp.url; }   // 图例里的土堆 / 罐子 / 地刺 / 商店用和地图上同一张贴图\n"
    "  document.body.classList.toggle('multi', multi());")
rep("// 楼层 / 宝箱 / 图例 三张卡同理（lm_fold_floors / lm_fold_legend）；图例在矮窗口（<860px）上第一次打开默认收起",
    "// 楼层 / 宝箱 / 图例 三张卡同理（lm_fold_floors / lm_fold_legend）；图例默认展开（放不下时卡片内部滚动）。折叠 / 展开后马上重算地图可用区域")
rep("  if (v == null && h.dataset.k === 'legend' && innerHeight < 860) v = '1';\n", "")
rep("  h.onclick = () => { const off = h.classList.toggle('off'); try { localStorage.setItem(k, off ? '1' : '0'); } catch (e) {} };",
    "  h.onclick = () => { const off = h.classList.toggle('off'); try { localStorage.setItem(k, off ? '1' : '0'); } catch (e) {} if (VW) relayout(); };")
rep("$('b-left').onclick = () => setSide(!SIDE.l, SIDE.r);",
    "$('b-left').onclick = () => setSide(!SIDE.l, SIDE.r);\n"
    "$('b-keys').onclick = e => { e.stopPropagation(); $('keys').classList.toggle('on'); };\n"
    "addEventListener('pointerdown', e => { if (!e.target.closest('#keys, #b-keys')) $('keys').classList.remove('on'); }, true);")
rep("  else if (e.key === 'h') { const on = !(SIDE.l || SIDE.r); setSide(on, on); }",
    "  else if (e.key === 'h') { const on = !(SIDE.l || SIDE.r); setSide(on, on); }\n  else if (e.key === '?') $('keys').classList.toggle('on');\n  else if (e.key === 'Escape') $('keys').classList.remove('on');")
rep("  const b = fitBox(); sc = Math.min(MA.w / b.w, MA.h / b.h);", "  if (mapArea()) ovL = null;       // 换层后包围盒长宽比变了，宝箱卡的避让方式（A / B）可能跟着变\n  const b = fitBox(); sc = Math.min(MA.w / b.w, MA.h / b.h);")
open(p,'w',encoding='utf-8').write(s)
print('ok', len(s))
