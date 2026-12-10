#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Scan the extracted managed hot-update DLLs for network / crypto / protocol evidence."""
import json
import os
import re

DLLDIR = 'apk_extract/dlls'
OUT = 'work/native/dll_scan.json'
GROUPS = {
    'socket': [r'\bSocket\b', r'\bTcpClient\b', r'\bUdpClient\b', r'\bNetworkStream\b',
               r'System\.Net\.Sockets', r'\bTcpListener\b', r'\bDns\b', r'\bIPEndPoint\b',
               r'getaddrinfo', r'\bconnect\b', r'\brecv\b', r'\bsend\b'],
    'ws': [r'WebSocket', r'ws://', r'wss://', r'WebSocketSharp', r'ClientWebSocket'],
    'kcp': [r'\bKCP\b', r'\bkcp\b', r'\bKcp\b', r'QUIC'],
    'serialize': [r'protobuf', r'ProtoBuf', r'MessagePack', r'FlatBuffer', r'\bJson\b',
                  r'\bMarshal\b', r'BinaryReader', r'BinaryWriter', r'MemoryStream',
                  r'Serialize', r'Deserialize', r'Marshal', r'Unmarshal', r'GJIPJDLMBIB'],
    'crypto': [r'\bAES\b', r'Rijndael', r'XXTEA', r'\bRC4\b', r'\bDES\b', r'\bXOR\b',
               r'\bxor\b', r'CryptoStream', r'\bMD5\b', r'\bSHA1\b', r'\bSHA256\b',
               r'\bHMAC\b', r'\bRSA\b', r'SM4', r'SM2', r'ChaCha', r'encrypt', r'decrypt',
               r'\b_key\b', r'\bsecret\b', r'handshake'],
    'netname': [r'NetworkManager', r'NetManager', r'SocketHandler', r'Connection',
                r'Packet', r'Message', r'Protocol', r'Session', r'Reconnect',
                r'Heartbeat', r'心跳', r'网关', r'连接', r'断线', r'重连'],
    'pvp': [r'\bClimbing\b', r'\bSpaceSceneSync\b', r'\bSceneSync\b', r'\bcmd\b',
            r'Battle', r'\bMatch\b', r'\bRoom\b', r'Fight'],
}
COMP = {g: [re.compile(p) for p in ps] for g, ps in GROUPS.items()}
STR = re.compile(rb'[\x20-\x7e]{5,}')


def strings(data, minlen=5):
    seen = {}
    for m in re.finditer(rb'[\x20-\x7e]{%d,}' % minlen, data):
        s = m.group().decode('latin1')
        if s not in seen:
            seen[s] = m.start()
    return seen


def main():
    out = {}
    rows = []
    for fn in sorted(os.listdir(DLLDIR)):
        path = os.path.join(DLLDIR, fn)
        if not os.path.isfile(path) or not fn.lower().endswith('.dll'):
            continue
        data = open(path, 'rb').read()
        st = strings(data)
        lib = {'size': len(data), 'mz': data[:2] == b'MZ', 'hits': {}}
        for g, rxs in COMP.items():
            hs = []
            for s, off in st.items():
                for rx in rxs:
                    if rx.search(s):
                        hs.append({'off': off, 'str': s[:200], 'pat': rx.pattern})
                        break
            lib['hits'][g] = hs
        out[fn] = lib
        rows.append((fn, len(data), {g: len(lib['hits'][g]) for g in GROUPS}))
    json.dump(out, open(OUT, 'w'), indent=1)
    print(f"{'dll':45s} {'size':>10s} " + ' '.join(f'{g:>9s}' for g in GROUPS))
    for fn, sz, c in rows:
        print(f'{fn:45s} {sz:10d} ' + ' '.join(f'{c[g]:9d}' for g in GROUPS))
    print('written', OUT)


if __name__ == '__main__':
    main()
