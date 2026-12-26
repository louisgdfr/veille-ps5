"""Aperçu : fabrique un Reel avec le montage actuel et l'envoie sur le bot Pépites (rien n'est publié)."""
import subprocess, sys, tempfile, time
from pathlib import Path
import aliexpress, reel, pepites_agent as pa
import ps5_watcher as base
cfg = base.load_config()
q = " ".join(sys.argv[1:]) or "lampe sablier projection"
r = next(x for x in aliexpress.chercher(q) if x["vendus"] > 0)
c = {"q": pa.nom_ali(r["titre"]), "nom": pa.nom_ali(r["titre"]).capitalize(), "prix_achat": r["prix"], "ali_url": r["url"]}
time.sleep(10)
with tempfile.TemporaryDirectory() as d:
    photos, ali = pa.trouver_photos(c, Path(d), [], {})
    out = str(Path(d) / "r.mp4")
    reel.fabriquer(out, c["nom"], "Le gadget que personne ne connaît encore", reel.atouts_du_titre(r["titre"]), "24,90 €", photos)
    import shutil; shutil.copy(out, "apercu.mp4")
    pa.envoyer_video(cfg, out, f"🎬 Aperçu (pas publié) : {c['nom']}")
