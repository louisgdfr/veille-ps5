import json, sys, time, urllib.request, pathlib
import aliexpress, reel
q = sys.argv[1] if len(sys.argv) > 1 else "lampe sablier projection"
t0 = time.time()
h = aliexpress._get("https://fr.aliexpress.com/w/wholesale-lampe-sablier-projection.html")
print("page", len(h), h.count('"itemList"'), h.count('"productId"'), h[:300].replace("\n", " "))
r = aliexpress.trouver(q)
print("AliExpress :", r and (r["titre"][:70], r["prix"], r["vendus"], len(r["images"])), f"{time.time()-t0:.1f}s")
photos = []
for k, u in enumerate((r or {}).get("images", [])[:5]):
    p = pathlib.Path(f"img{k}.jpg")
    req = urllib.request.Request(u, headers={"User-Agent": aliexpress.UA})
    p.write_bytes(urllib.request.urlopen(req, timeout=30).read()); photos.append(str(p))
t1 = time.time()
reel.fabriquer("essai.mp4", "Lampe sablier à projection", "Hypnotisant, impossible d'arrêter de regarder",
               ["Le sable coule et projette des ombres sur le mur", "Trois couleurs, parfait dans le noir"], "29,90 €", photos)
print(f"Reel : {time.time()-t1:.1f}s")
