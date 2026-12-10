import sys, collections, UnityPy

path = sys.argv[1]
env = UnityPy.load(path)
print("files:", list(env.files.keys())[:5], "count", len(env.files))
c = collections.Counter()
names = []
for obj in env.objects:
    c[obj.type.name] += 1
    if obj.type.name in ("GameObject", "Scene", "TerrainData", "Texture2D", "Mesh"):
        try:
            d = obj.read()
            names.append((obj.type.name, getattr(d, "m_Name", "?")))
        except Exception as e:
            names.append((obj.type.name, "ERR"))
print(c.most_common(30))
print(len(names))
for t, n in names[:40]:
    print(t, n)
