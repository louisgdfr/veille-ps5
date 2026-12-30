"""Aperçus envoyés sur le bot Pépites (rien n'est publié) :
  python3 reel_sec.py refaire PID [PID…]   -> nouvelle version d'un Reel déjà publié, bouton « Publier cette version »
  python3 reel_sec.py [recherche AliExpress] -> essai du montage sur un produit AliExpress"""
import json, shutil, sys, tempfile, time
from pathlib import Path
import aliexpress, ambiance, reel, pepites_agent as pa
import ps5_watcher as base
cfg = base.load_config()
if sys.argv[1:2] == ["refaire"]:
    etat = json.loads(pa.ETAT.read_text())
    for pid in sys.argv[2:]:
        etat["produits"][pid].pop("msg_suivi", None)
        pa.fabriquer_reel(cfg, etat, pid, False, apercu=True)
    sys.exit(0)
q = " ".join(sys.argv[1:]) or "lampe sablier projection"
r = next(x for x in aliexpress.chercher(q) if x["vendus"] > 0)
c = {"q": pa.nom_ali(r["titre"]), "nom": pa.nom_ali(r["titre"]).capitalize(), "prix_achat": r["prix"], "ali_url": r["url"], "image": r["image"]}
time.sleep(10)
with tempfile.TemporaryDirectory() as d:
    photos, ali = pa.trouver_photos(c, Path(d), [], {})
    out = str(Path(d) / "r.mp4")
    reel.fabriquer(out, c["nom"], "", reel.atouts_du_titre(r["titre"]), pa._cible_prix(r["prix"], "24,90 €"), photos,
                   ambiances=ambiance.telecharger(c["nom"], Path(d)))
    shutil.copy(out, "apercu.mp4")
    pa.envoyer_video(cfg, out, f"🎬 Aperçu (pas publié) : {c['nom']}")
