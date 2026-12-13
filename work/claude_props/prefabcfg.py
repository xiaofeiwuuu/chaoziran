"""Tolerant parse of UGC2PrefabConfig -> {id: dict(name, icon, res, size)}"""
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
import sys; sys.path.insert(0,_ROOT)
import cfgparse, struct
def tolerant(b):
    out={}; i=0; n=len(b)
    try:
        while i<n:
            key,i=cfgparse.rv(b,i); f,w=key>>3,key&7
            if w==0: v,i=cfgparse.rv(b,i)
            elif w==5: v=struct.unpack('<f',b[i:i+4])[0]; i+=4
            elif w==1: v=b[i:i+8]; i+=8
            elif w==2: ln,i=cfgparse.rv(b,i); v=b[i:i+ln]; i+=ln
            else: break
            out.setdefault(f,[]).append(v)
    except Exception: pass
    return out
def load(path=_ROOT + '/cfg/config__UGC2PrefabConfig.bin'):
    b=open(path,'rb').read(); i=0; res={}
    while i+3<=len(b):
        ln=int.from_bytes(b[i:i+3],'big'); i+=3; r=tolerant(b[i:i+ln]); i+=ln
        s=lambda f:(r.get(f,[b''])[0].decode('utf8','replace') if isinstance(r.get(f,[b''])[0],bytes) else '')
        if 1 in r: res[r[1][0]]=dict(name=s(2),icon=s(4),res=s(39) or s(5),res5=s(5),size=s(9))
    return res
if __name__=='__main__':
    c=load(); print(len(c))
    for k in map(int,sys.argv[1:]): print(k,c.get(k))
