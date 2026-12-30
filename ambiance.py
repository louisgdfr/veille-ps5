"""Séquences d'ambiance filmées (Mixkit), pour que les Reels ne soient plus un diaporama de photos.

Seules les vidéos sous « Stock Video Free License » (usage commercial permis, sans attribution) sont prises : la licence est
lue dans la page de chaque vidéo. Ce ne sont PAS des images du produit : le montage les signale « Images d'illustration ».

  python3 ambiance.py "platine vinyle"      -> liste les séquences retenues
"""
import concurrent.futures as cf
import random
import re
import subprocess
import sys
import unicodedata
import urllib.parse
from pathlib import Path

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
SITE = "https://mixkit.co"
# objet (motif sur le nom sans accents) -> [(recherche, mots dont un au moins doit être dans le titre de la vidéo)]
THEMES = [
    (r"platine|vinyl|tourne.?disque|\bdj\b", [("vinyl", "vinyl record turntable dj"), ("record player", "vinyl record turntable")]),
    (r"enceinte|haut.?parleur|speaker|karaoke|micro", [("dancing", "dancing dance"), ("party", "party dancing")]),
    (r"casque|ecouteur|airpods", [("headphones", "headphones music listening")]),
    (r"projecteur|galax|etoile|aurore|lune", [("starry sky", "stars starry sky galaxy"), ("bedroom night", "bedroom bed night")]),
    (r"lamp|veilleuse|neon|\bled\b|lumi|guirlande", [("bedroom", "bedroom bed"), ("string lights", "string fairy lights")]),
    (r"parfum|brume|diffuseur|humidificateur|bougie", [("perfume", "perfume scent spray"), ("candle", "candle candles")]),
    (r"maquillage|beaute|miroir|cheveu|lisseur|brosse|ongle|skincare", [("makeup", "makeup make-up mirror beauty lipstick"), ("skincare", "skin skincare face cream")]),
    (r"sneaker|basket|chaussure", [("sneakers", "sneakers shoes sneaker")]),
    (r"cafe|tasse|mug|moka|expresso", [("coffee", "coffee cup espresso")]),
    (r"cuisine|blender|cuisson|mixeur|couteau", [("cooking", "cooking kitchen chef")]),
    (r"gaming|manette|console|clavier|souris|setup|bureau", [("gaming", "gaming gamer video-game keyboard"), ("desk", "desk computer")]),
    (r"telephone|smartphone|chargeur|photo|polaroid|camera", [("phone", "phone smartphone cellphone"), ("polaroid", "polaroid camera photo")]),
    (r"sable|sablier|aquarium|fluide|liquide", [("sand", "sand hourglass"), ("ink water", "ink water liquid")]),
    (r"sport|muscu|fitness|massage", [("fitness", "fitness gym workout exercise")]),
]
INTERDITS = re.compile(r"police|gun|weapon|blood|cemetery|funeral|bikini|lingerie|child|baby|kid|girl-posing|wedding|bride|ballerina|ballet|monster|halloween|zombie|clown|mask|poker|casino|cards|restless|speaker|desert|hospital|sick|sad|depress|naked|shower|smoking|cigarette")


def _norm(t):
    return unicodedata.normalize("NFKD", t.lower()).encode("ascii", "ignore").decode()


def _get(url):
    r = subprocess.run(["curl", "-sL", "-m", "20", "-A", UA, url], capture_output=True, timeout=30)
    return r.stdout.decode("utf-8", "replace")


def _candidats(terme, mots):
    """Pages de vidéos dont le titre parle vraiment du sujet ; les verticales d'abord."""
    accepte, vus, out = set(mots.split()), set(), []
    q = urllib.parse.quote(terme.replace(" ", "-"))
    for url, vertical in ((f"{SITE}/free-stock-video/discover/{q}/?orientation=vertical", True), (f"{SITE}/free-stock-video/{q}/", False)):
        for slug, vid in re.findall(r'href="/free-stock-video/([a-z0-9-]+)-(\d+)/"', _get(url)):
            if vid in vus or INTERDITS.search(slug) or not any(re.search(rf"(^|-){re.escape(m)}(-|$)", slug) for m in accepte):
                continue
            vus.add(vid)
            out.append((slug, vid, vertical))
    return out


def _libre(c):
    slug, vid, vertical = c
    h = _get(f"{SITE}/free-stock-video/{slug}-{vid}/")
    m = re.search(r'"license":"https://mixkit\.co/license/#(\w+)"', h)
    return c if m and m.group(1) == "videoFree" else None


def chercher(nom: str, n: int = 3) -> list:
    t = _norm(nom)
    recherches = next((r for motif, r in THEMES if re.search(motif, t)), [])
    out = []
    for terme, mots in recherches:
        c = _candidats(terme, mots)
        vert, large = [x for x in c if x[2]], [x for x in c if not x[2]]
        random.shuffle(vert), random.shuffle(large)
        with cf.ThreadPoolExecutor(4) as ex:
            out += [x for x in ex.map(_libre, (vert + large)[:8]) if x]
        if len(out) >= n:
            break
    return sorted(out, key=lambda x: not x[2])[:n]


def telecharger(nom: str, dossier: Path, n: int = 3) -> list[str]:
    """Jamais bloquant : sans séquence trouvée, le Reel se fait avec les photos seules."""
    chemins = []
    try:
        for slug, vid, _ in chercher(nom, n):
            for q in ("1080", "720"):
                dest = Path(dossier) / f"amb{vid}.mp4"
                r = subprocess.run(["curl", "-sfL", "-m", "60", "--max-filesize", "90000000", "-A", UA, "-o", str(dest),
                                    f"https://assets.mixkit.co/videos/{vid}/{vid}-{q}.mp4"])
                if r.returncode == 0 and dest.exists() and dest.stat().st_size > 100_000:
                    chemins.append(str(dest))
                    print("ambiance :", slug, q)
                    break
    except Exception as e:
        print("ambiance indisponible :", repr(e))
    return chemins


if __name__ == "__main__":
    for x in chercher(" ".join(sys.argv[1:]) or "lampe"):
        print(x)
