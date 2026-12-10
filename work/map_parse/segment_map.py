#!/usr/bin/env python3
"""Segment the in-game map screenshot into room blobs and corridor blobs."""
import cv2, numpy as np, sys, json

src = sys.argv[1] if len(sys.argv) > 1 else "logs/shots/shot_200115.png"
img = cv2.imread(src)
crop = img[10:1150, 120:2460]
cv2.imwrite("work/map_parse/crop.png", crop)
b, g, r = crop[:,:,0].astype(int), crop[:,:,1].astype(int), crop[:,:,2].astype(int)
v = crop.max(axis=2)
# rooms: reddish-brown, moderately dark
room = ((r > b + 6) & (r > g + 4) & (v > 40) & (v < 140)).astype(np.uint8)
# corridors: blue-gray, brighter, blue >= red
corr = ((b >= r) & (b > 60) & (v > 70) & (v < 200)).astype(np.uint8)
k = np.ones((5,5), np.uint8)
room = cv2.morphologyEx(room, cv2.MORPH_CLOSE, k)
corr = cv2.morphologyEx(corr, cv2.MORPH_CLOSE, k)
for name, m in (("room", room), ("corr", corr)):
    n, lab, stats, cent = cv2.connectedComponentsWithStats(m, 8)
    blobs = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 1500: continue
        blobs.append({"x": int(x), "y": int(y), "w": int(w), "h": int(h), "area": int(area)})
    blobs.sort(key=lambda z: -z["area"])
    print(name, "blobs", len(blobs))
    for bb in blobs[:8]: print("   ", bb)
    json.dump(blobs, open("work/map_parse/%s_blobs.json" % name, "w"), indent=1)
    vis = crop.copy()
    for bb in blobs:
        cv2.rectangle(vis, (bb["x"], bb["y"]), (bb["x"]+bb["w"], bb["y"]+bb["h"]), (0,255,0), 3)
    cv2.imwrite("work/map_parse/%s_vis.png" % name, vis)
