#!/usr/bin/env python3
"""TASK26 只读扫描：每局布局 + 852 里所有“箱子 / 生成点”相关运行期实体的完整属性历史 -> pickle"""
import sys, os, pickle, collections
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..', '..')).replace('\\', '/')
ROOT = _ROOT
sys.path.insert(0, ROOT + '/work/live')
path, out = sys.argv[1], sys.argv[2]; sys.argv = sys.argv[:1]
import live_map_v2 as V
RD = V.RD
def pname(pid): return (RD.PREFAB.get(pid) or {}).get('name') or V.DB.name.get(pid) or '?'
def pkind(pid): return (RD.PREFAB.get(pid) or {}).get('kind')
def interesting(pid):
    n = pname(pid)
    return pkind(pid) in (49, 146) or any(w in n for w in ('椁', '棺', '宝箱', '生成点'))
games = []          # 每份布局一局
cur = {'ts': 0.0}
def on_layout(msg, raw):
    ents = {}
    for e in V.ents_of(msg):
        ents[V.ent_id(e)] = (V.ent_pid(e), V.ent_pos(e), V.ent_yaw(e), V.ent_type(e), {k: v for k, v in e.items() if k not in (V.F_EID, V.F_PID, V.F_EPOS, V.F_EROT, V.F_ETYPE)})
    games.append({'ts': cur['ts'], 'space': V.first(msg, V.F_SPACE), 'ents': ents, 'raw_len': len(raw or b''), 'sessions': {},
                  'top': {k: (v if k not in (V.F_ENTS, V.F_DOORS) else len(v)) for k, v in msg.items()}})
    print('[layout] %.0f space=%s ents=%d' % (cur['ts'], games[-1]['space'], len(ents)), flush=True)
tw = V.TcpWatch(on_layout=on_layout)
flows = V.NC.UdpFlows()
stop = type('S', (), {'is_set': lambda s: False})()
nmsg = 0; fail = 0
for rec in V.pcap_records(path, False, stop):
    if rec is None: continue
    ts = cur['ts'] = rec[0]
    r = V.parse_ip(rec[1], rec[2])
    if not r: continue
    proto, key, seq, pay = r
    if proto == 'tcp': tw.feed(key, seq, pay); continue
    body = flows.payload(key, pay)
    if not body or body[:4] != b'\x00\x03\x03\x54': continue
    if not games: games.append({'ts': ts, 'space': None, 'ents': {}, 'sessions': {}, 'top': {}, 'raw_len': 0})
    g = games[-1]
    try: msg = V.dec.decode('JNEHOJNBJPA', body[4:])
    except Exception: fail += 1; continue
    nmsg += 1
    s = g['sessions'].get(key)
    if s is None: s = g['sessions'][key] = {'t0': ts, 't1': ts, 'n': 0, 'mv': {}, 'kinds': collections.Counter(), 'lidpid': collections.Counter(), 'me': []}
    s['t1'] = ts; s['n'] += 1
    for r_ in msg.get(V.F_RECS, []):
        rid = V.first(r_, V.F_RID); lid = V.first(r_, V.F_LID); kind = V.first(r_, V.F_KIND)
        attrs = r_.get(V.F_ATTRS, [])
        m = s['mv'].get(rid)
        if m is None:
            if kind == V.K_ACTOR:
                if lid == 27042035:
                    for a in attrs:
                        if V.first(a, V.F_AID) == 1:
                            p = V._xyz(a, 1000)
                            if p and (not s['me'] or ts - s['me'][-1][0] >= 1.0): s['me'].append((ts, p))
                continue
            s['kinds'][kind] += 1
            pid = g['ents'].get(lid, (None,))[0]
            s['lidpid'][(kind, pid)] += 1
            m = s['mv'][rid] = {'lid': lid, 'kind': kind, 'pid': pid, 't0': ts, 'h': [], 'keep': pid is not None and interesting(pid), 'extra': {k: v for k, v in r_.items() if k not in (V.F_RID, V.F_LID, V.F_KIND, V.F_ATTRS)}}
        elif kind == V.K_ACTOR and lid == 27042035:
            pass
        if lid and m['lid'] is None:
            m['lid'] = lid; m['pid'] = g['ents'].get(lid, (None,))[0]; m['keep'] = m['pid'] is not None and interesting(m['pid'])
        ids = [V.first(a, V.F_AID) for a in attrs]
        if not m['keep'] and (73 in ids or 177 in ids): m['keep'] = True      # BoxState / BoxOpen：无论 prefab 是什么都留
        if m['keep'] or len(m['h']) < 3:
            for a in attrs:
                m['h'].append((ts, V.first(a, V.F_AID), V._vals(a), V.first(a, V.F_ASCALE, 0), a.get(V.F_ABLOB), {k: v for k, v in a.items() if k not in (V.F_AID, V.F_AVALS, V.F_ASCALE, V.F_ABLOB)}))
    # 自己的坐标（kind==ACTOR 且已建过记录的走不到上面，单独处理）
    for r_ in msg.get(V.F_RECS, []):
        if V.first(r_, V.F_KIND) == V.K_ACTOR and V.first(r_, V.F_LID) == 27042035:
            for a in r_.get(V.F_ATTRS, []):
                if V.first(a, V.F_AID) == 1:
                    p = V._xyz(a, 1000)
                    if p and (not s['me'] or ts - s['me'][-1][0] >= 1.0): s['me'].append((ts, p))
    gone = []
    for v in msg.get(V.F_GONE, []): gone.extend(v if isinstance(v, list) else [v])
    for rid in gone:
        m = s['mv'].get(rid)
        if m is not None: m['gone'] = ts
for g in games:
    for s in g['sessions'].values():
        s['mv'] = {rid: m for rid, m in s['mv'].items() if m['keep']}
pickle.dump(games, open(out, 'wb'))
print('done', path, 'games', len(games), 'msgs', nmsg, 'fail', fail, 'NET', dict(V.NET))
