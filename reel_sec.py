"""Essai de la voix clonée sur GitHub (installation + durée), SANS envoi ni publication.
Modèle de voix pour l'essai : une phrase de la voix de synthèse (pas la voix de l'utilisateur)."""
import os, subprocess, tempfile, time
from pathlib import Path
os.environ["IG_CLE"] = "cle-essai-ci"
import tts, reel
with tempfile.TemporaryDirectory() as d:
    tts.REF_ENC = Path(d) / "ref.enc"
    tts.dire("Bonjour, je te présente une petite trouvaille de la semaine. Franchement, pour le prix, ça fait son effet.", f"{d}/ref.wav")
    tts.enregistrer_reference(f"{d}/ref.wav")
    t = time.time()
    tts._venv_clone()
    print("INSTALL", round(time.time() - t), "s")
    t = time.time()
    lignes = [l["voix"] for l in reel.script("Projecteur galaxie", "", ["Ça projette une galaxie sur ton plafond."], "24,90 €")]
    r = tts.dire_tout(lignes, d, "clone")
    print("CLONE", round(time.time() - t), "s pour", round(sum(x[1] for x in r), 1), "s de voix", [Path(x[0]).name for x in r])
