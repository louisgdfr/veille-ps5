"""Essai complet SANS envoi ni publication : photos AliExpress exactes + atouts + montage."""
import subprocess, tempfile
from pathlib import Path
import aliexpress, reel, pepites_agent as pa
r = next(x for x in aliexpress.chercher("lampe sablier projection") if x["vendus"] > 0)
c = {"q": pa.nom_ali(r["titre"]), "nom": pa.nom_ali(r["titre"]).capitalize(), "prix_achat": r["prix"],
     "ali_url": r["url"], "atouts": []}
print("PRODUIT", c["q"], r["prix"], r["titre"][:90])
import time; time.sleep(20)
with tempfile.TemporaryDirectory() as d:
    photos, ali = pa.trouver_photos(c, Path(d), [], {})
    print("PHOTOS", len(photos))
    atouts = reel.atouts_du_titre(c["nom"] + " " + (ali or {}).get("titre", "") + " " + r["titre"])
    print("ATOUTS", atouts)
    for l in reel.script(c["nom"], "Le gadget que personne ne connaît encore", atouts, "29,90 €"):
        print("  VOIX", l["role"], "|", l["voix"])
    out = str(Path(d) / "r.mp4")
    reel.fabriquer(out, c["nom"], "Le gadget que personne ne connaît encore", atouts, "29,90 €", photos)
    print("DUREE", subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size", "-of", "csv=p=0", out],
                                  capture_output=True, text=True).stdout.strip())
