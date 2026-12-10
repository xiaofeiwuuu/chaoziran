"""Decode a GJIPJDLMBIB protobuf (raw) into rooms + prop marks."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'proto'))
from decode import Schema, Decoder

import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import roomdb as RD
# 房间 prefab -> 贴图键：全部来自自动房间表（UGC2PrefabConfig 里 f12==40 且有小地图贴图的 prefab，取第 1 张）。
# 以前这里手写 12 个地宫房型；现在 248 个带贴图的房间 prefab 都认（精绝 / 昆仑 / 云南 / 秦陵 …）。
NAMES = RD.room_names()
CHEST = {10145}
TRAP = {10170}
ENTRANCE = {10018, 10100}
MOUND = {800141}

_schema = Schema(); _dec = Decoder(_schema)

def _v3(o):
    if not o: return (0.0, 0.0, 0.0)
    o = o[0]
    return tuple((o.get(k) or [0.0])[0] for k in ('KJJAIIOLENN', 'OAODCIEKHAH', 'CFHCKMCEDLN'))

def is_placeholder(x, z):
    return abs(x - 100.0) < 0.01 and abs(z - 100.0) < 0.01

def decode_bytes(data):
    return _dec.decode('GJIPJDLMBIB', data)

def extract(msg):
    doors = []
    for c in msg.get('CPHMHCPHKIN', []):
        a = (c.get('HBLKOBICMOH') or [None])[0]
        b = (c.get('OFBKGIJMCJI') or [None])[0]
        p = _v3(c.get('ALBFACMBDEC'))
        doors.append((a, b, p[0], p[2]))
    ids = set()
    for a, b, _, _ in doors:
        if a is not None: ids.add(a)
        if b is not None: ids.add(b)
    unknown = {}
    rooms, marks = [], {'chest': [], 'trap': [], 'entrance': [], 'mound': [], 'dragon': [], 'shop': [], 'jar': []}
    for e in msg.get('KMMNMELFDOI', []):
        eid = (e.get('GBKPIAPPCME') or [None])[0]
        pid = (e.get('PBNJGHJGPLN') or [0])[0]
        p = _v3(e.get('HOCJJPLIFDP'))
        x, z = p[0], p[2]
        yaw = _v3(e.get('IKDJIBBHJEA'))[1]
        if pid in NAMES and eid in ids:
            rooms.append({'id': eid, 'name': NAMES[pid], 'x': x, 'z': z, 'yaw': yaw})
            continue
        if eid in ids and pid not in NAMES:        # 门连接表里出现、但自动房间表里没有贴图的 prefab：记下来报警
            unknown[pid] = unknown.get(pid, 0) + 1
        if is_placeholder(x, z): continue
        rec = (x, z, yaw)
        if pid in CHEST: marks['chest'].append((x, z, yaw, eid))
        elif pid in TRAP: marks['trap'].append(rec)
        elif pid in ENTRANCE: marks['entrance'].append(rec)
        elif pid in MOUND: marks['mound'].append(rec)
        elif pid == 100025: marks['dragon'].append(rec)
        elif pid == 10175: marks['shop'].append(rec)
        elif pid == 10166: marks['jar'].append(rec)
    return {'rooms': rooms, 'marks': marks, 'doors': doors, 'spaceId': (msg.get('NCJFJOMJNMB') or [None])[0],
            'unknown': unknown}
