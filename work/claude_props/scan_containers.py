"""Scan hash-named / apk bundles for container asset names matching patterns."""
import json,sys,os,re,UnityPy,glob
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
ROOT=_ROOT + '/'
ai=json.load(open(ROOT+'asset_index.json'))
pats=re.compile(sys.argv[1],re.I)
paths=[v for k,v in ai.items() if '/' not in k]
paths+=[p for p in glob.glob(ROOT+'game-data/apk_assets/**/*',recursive=True) if os.path.isfile(p) and os.path.getsize(p)<30e6]
paths+=[v for k,v in ai.items() if k.startswith('s_')]
seen=set();hits=[]
for i,p in enumerate(paths):
    if p in seen: continue
    seen.add(p)
    try:
        env=UnityPy.load(p)
        for name in env.container.keys():
            if pats.search(name): hits.append((name,p)); print(name,p,flush=True)
    except Exception as ex: pass
print('scanned',len(seen),'hits',len(hits))
