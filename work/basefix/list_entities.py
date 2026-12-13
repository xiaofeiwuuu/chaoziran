import json,sys
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
sys.path.insert(0,_ROOT + '/work/live')
import layout_parse as LP
m=json.load(open(_ROOT + '/work/basefix/layout_0.json'))
lay=LP.extract(m)
print('rooms',len(lay['rooms']))
for r in lay['rooms']: print(r)
print('doors'); 
for d in lay['doors']: print(d)
print('type100')
for e in m['KMMNMELFDOI']:
    if (e.get('EHDOEHGAENH') or [0])[0]==100:
        p=LP._v3(e.get('HOCJJPLIFDP')); y=LP._v3(e.get('IKDJIBBHJEA'))
        print(e['PBNJGHJGPLN'][0],e['GBKPIAPPCME'][0],[round(v,2) for v in p],[round(v,1) for v in y],[k for k in e if k not in('PBNJGHJGPLN','GBKPIAPPCME','HOCJJPLIFDP','IKDJIBBHJEA','EHDOEHGAENH')])
