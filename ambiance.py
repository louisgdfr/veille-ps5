"""Séquences d'ambiance filmées, pour que les Reels ne soient plus un diaporama de photos.

Bibliothèque fixe : chaque vidéo Mixkit ci-dessous a été vérifiée le 30/12/2026 sous « Stock Video Free License » (usage
commercial permis, sans attribution). On n'interroge pas le site à chaque Reel (il se protège des robots) : on télécharge
seulement le fichier, gardé ensuite dans le cache « ambiances/ », jamais déposé dans ce dépôt public.
Ce ne sont PAS des images du produit : le montage les signale « Images d'illustration ».

  python3 ambiance.py "platine vinyle"
"""
import random
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

CACHE = Path(__file__).resolve().parent / "ambiances"
# motif sur le nom (sans accents) -> (numéro Mixkit, position horizontale du sujet pour le recadrage vertical)
BIBLIO = [
    (r"platine|vinyl|tourne.?disque", [(48459, 0.45)]),
    (r"enceinte|haut.?parleur|karaoke|boule disco|\bdj\b", [(3922, 0.5), (48459, 0.45)]),
    (r"projecteur|galax|etoile|aurore|\blune\b|planete|astronaute", [(10416, 0.5), (3111, 0.6)]),
    (r"parfum", [(20766, 0.78), (21694, 0.35)]),
    (r"cafe|tasse|mug|moka|expresso", [(43268, 0.5)]),
    (r"lamp|veilleuse|neon|\bled\b|guirlande", [(1793, 0.5), (3111, 0.6)]),
]


def choisir(nom: str) -> list[tuple]:
    t = unicodedata.normalize("NFKD", nom.lower()).encode("ascii", "ignore").decode()
    ids = list(next((v for motif, v in BIBLIO if re.search(motif, t)), []))
    random.shuffle(ids)
    return ids


def _ffmpeg() -> str:
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    import imageio_ffmpeg                                   # sur le Mac
    return imageio_ffmpeg.get_ffmpeg_exe()


def telecharger(nom: str, n: int = 3) -> list[str]:
    """Jamais bloquant : sans séquence, le Reel se fait avec les photos seules."""
    out = []
    try:
        CACHE.mkdir(exist_ok=True)
        for vid, x in choisir(nom)[:n]:
            dest = CACHE / f"{vid}.mp4"
            if not dest.exists():
                for q in ("1080", "720"):
                    tmp = dest.with_suffix(".tmp")
                    r = subprocess.run(["curl", "-sfL", "-m", "60", "--max-filesize", "90000000", "-o", str(tmp),
                                        f"https://assets.mixkit.co/videos/{vid}/{vid}-{q}.mp4"])
                    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 100_000:
                        # version de travail verticale et légère, cadrée sur le sujet
                        fini = dest.with_suffix(".part.mp4")
                        subprocess.run([_ffmpeg(), "-y", "-v", "error", "-t", "12", "-i", str(tmp), "-an", "-vf",
                                        f"crop='min(iw,ih*9/16)':ih:(iw-ow)*{x}:0,scale=720:1280:flags=lanczos,setsar=1,eq=gamma=1.2",
                                        "-c:v", "libx264", "-crf", "17", "-preset", "fast", str(fini)], check=True)
                        tmp.unlink()
                        fini.rename(dest)
                        break
            if dest.exists():
                out.append(str(dest))
    except Exception as e:
        print("ambiance indisponible :", repr(e))
    print("ambiances :", [Path(x).stem for x in out])
    return out


if __name__ == "__main__":
    print(telecharger(" ".join(sys.argv[1:]) or "lampe"))
