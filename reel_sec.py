"""Aperçu du montage v3 : fabrique 2 Reels et les envoie sur le bot Pépites (rien n'est publié)."""
import subprocess, tempfile, time
from pathlib import Path
import aliexpress, reel, pepites_agent as pa
import ps5_watcher as base
cfg = base.load_config()
for q, prix in [("projecteur galaxie astronaute", "24,90 €"), ("lampe sablier projection", "34,90 €")]:
    r = next(x for x in aliexpress.chercher(q) if x["vendus"] > 0)
    c = {"q": pa.nom_ali(r["titre"]), "nom": pa.nom_ali(r["titre"]).capitalize(), "prix_achat": r["prix"],
         "ali_url": r["url"], "atouts": []}
    print("PRODUIT", c["q"], r["prix"], r["titre"][:90])
    time.sleep(10)
    with tempfile.TemporaryDirectory() as d:
        photos, ali = pa.trouver_photos(c, Path(d), [], {})
        atouts = reel.atouts_du_titre(c["nom"] + " " + r["titre"])
        out = str(Path(d) / "r.mp4")
        t = time.time()
        reel.fabriquer(out, c["nom"], "Le gadget que personne ne connaît encore", atouts, prix, photos)
        print("RENDU", round(time.time() - t), "s", subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
              "-of", "csv=p=0", out], capture_output=True, text=True).stdout.strip())
        pa.envoyer_video(cfg, out, f"🎬 Aperçu du nouveau montage (pas publié) : {c['nom']}\nDis-moi ce que tu en penses !")
    time.sleep(15)
