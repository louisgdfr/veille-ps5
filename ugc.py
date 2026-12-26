"""
Plans « face caméra » : une main qui prend et montre le produit, générés à partir des vraies photos par
le modèle Wan 2.2 (image -> vidéo) via des espaces Hugging Face publics et gratuits (quota limité par jour).

  generer(photo_jpg, nom, dossier) -> chemin mp4 (3,5 s, 480x832) ou None (quota épuisé, service en panne…)

Pour que le produit reste EXACTEMENT le même (pas de produit inventé = pas de tromperie), la vidéo est
ancrée sur la même photo au début et à la fin, puis on vérifie image par image que le produit ne dérive pas
(on coupe la vidéo au premier signe de transformation).
Variable facultative HF_TOKEN (compte Hugging Face gratuit) : quota plus grand.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

ESPACES = [("r3gm/wan2-2-fp8da-aoti-preview2", True), ("zerogpu-aoti/wan2-2-fp8da-aoti-faster", False)]
NEGATIF = ("phone, smartphone, mobile phone, screen, morphing, transformation, different object, object changes shape, "
           "extra fingers, deformed hands, fused fingers, text, subtitles, watermark, logo, blurry, static image, cartoon")
# nom français -> nom anglais générique (le modèle comprend mieux), sinon description neutre
NOMS_EN = [("sablier", "sand art lamp"), ("sable", "sand art lamp"), ("projecteur", "star projector"), ("veilleuse", "night light"), ("humidificateur", "humidifier"),
           ("diffuseur", "diffuser"), ("lampe", "lamp"), ("peluche", "plush toy"), ("porte-cl", "keychain"),
           ("porte cl", "keychain"), ("bracelet", "bracelet"), ("collier", "necklace"), ("bague", "ring"),
           ("tasse", "mug"), ("mug", "mug"), ("gourde", "bottle"), ("bouteille", "bottle"), ("jeu", "game"),
           ("balle", "squishy ball"), ("squishy", "squishy toy"), ("fidget", "fidget toy"), ("stylo", "pen"),
           ("scelleuse", "bag sealer"), ("touche", "keycaps"), ("clavier", "keyboard"), ("enceinte", "speaker"),
           ("horloge", "clock"), ("reveil", "alarm clock"), ("réveil", "alarm clock"), ("plaque", "plaque"),
           ("maquette", "miniature model"), ("book nook", "miniature book nook"), ("cadre", "frame")]


def nom_anglais(nom: str) -> str:
    n = (nom or "").lower()
    return next((en for fr, en in NOMS_EN if fr in n), "decorative item")
GESTES = [
    "A person's hand reaches in from the side, picks up the {obj} and tilts it slowly toward the camera, then sets it back down.",
    "A person's hands hold the {obj} in front of the camera and turn it slightly to show it off, then put it back.",
    "A finger gently taps the {obj}, then the hand lifts it a little toward the camera and puts it back.",
]


def _client(espace):
    from gradio_client import Client
    tok = os.environ.get("HF_TOKEN")
    try:
        return Client(espace, verbose=False, hf_token=tok) if tok else Client(espace, verbose=False)
    except TypeError:
        return Client(espace, verbose=False, token=tok) if tok else Client(espace, verbose=False)


def _images(video: str, w=96, h=166):
    """Images réduites de la vidéo (pour la vérification de dérive)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-vf", f"scale={w}:{h}", "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(r, np.uint8).reshape(-1, h, w, 3).astype(np.float32)


def _derive(video: str) -> float:
    """Durée (s) pendant laquelle l'image reste fidèle à la première (le produit ne se transforme pas).
    Mesure : histogramme couleur de la zone centrale + structure grossière, comparés à l'image 0."""
    try:
        im = _images(video)
    except Exception:
        return 0.0
    if len(im) < 4:
        return 0.0
    fps = 16.0
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                            "-of", "csv=p=0", video], capture_output=True, text=True).stdout.strip()
        a, b = r.split("/")
        fps = float(a) / float(b)
    except Exception:
        pass
    h, w = im.shape[1:3]
    zone = im[:, h // 5: 4 * h // 5, w // 6: 5 * w // 6]

    def hist(x):
        q = (x // 32).astype(int)
        idx = q[..., 0] * 64 + q[..., 1] * 8 + q[..., 2]
        hh = np.bincount(idx.ravel(), minlength=512).astype(float)
        return hh / hh.sum()
    h0 = hist(zone[0])
    g0 = zone[0].mean(2)
    g0 = (g0 - g0.mean()) / (g0.std() + 1e-6)
    for k in range(1, len(zone)):
        inter = np.minimum(h0, hist(zone[k])).sum()                  # 1 = mêmes couleurs
        g = zone[k].mean(2)
        g = (g - g.mean()) / (g.std() + 1e-6)
        corr = float((g0 * g).mean())                                # structure (mains comprises : tolérant)
        if inter < 0.55 or corr < 0.25:
            return k / fps
    return len(zone) / fps


def generer(photo: str, nom: str, dossier: str, geste: int = 0, log=print, delai: float = 300) -> str | None:
    """Une vidéo « main qui montre le produit » ; None si aucun espace gratuit ne répond à temps."""
    try:
        from gradio_client import handle_file
    except ImportError:
        log("Plans IA : gradio_client absent")
        return None
    obj = nom_anglais(nom)
    prompt = ("Realistic handheld camera footage, natural indoor light, close-up of the " + obj + " in the center. "
              + GESTES[geste % len(GESTES)].format(obj=obj)
              + f" The {obj} stays exactly the same, same shape and colors, nothing transforms. Only hands, no phone.")
    debut = time.time()
    if time.time() - QUOTA["epuise"] < 3 * 3600:
        return None
    for espace, ancre_fin in ESPACES:
        if time.time() - debut > delai:
            break
        try:
            c = _client(espace)
            if ancre_fin:
                r = c.predict(input_image=handle_file(photo), last_image=handle_file(photo), prompt=prompt,
                              negative_prompt=NEGATIF, duration_seconds=3.5, api_name="/generate_video")
            else:
                r = c.predict(handle_file(photo), prompt, 6, NEGATIF, 3.5, 1, 1, 42, True, api_name="/generate_video")
            v = r[0]
            v = v.get("video") if isinstance(v, dict) else v
            if not v or not Path(v).exists():
                raise RuntimeError(f"réponse inattendue : {str(r)[:120]}")
            sortie = str(Path(dossier) / f"ugc{geste}.mp4")
            shutil.copy(v, sortie)
            ok = _derive(sortie)
            log(f"Plans IA : {espace} -> {ok:.1f} s fidèles au produit")
            if ok < 1.4:
                continue                                             # produit transformé trop tôt : on jette
            if ok < 3.4:                                             # on coupe avant la dérive
                tmp = sortie + ".c.mp4"
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", sortie, "-t", f"{ok - 0.15:.2f}", "-an", tmp], check=True)
                Path(tmp).replace(sortie)
            return sortie
        except Exception as e:
            log(f"Plans IA : {espace} indisponible ({str(e)[:160]})")
            if "exceeded" in str(e).lower() and "quota" in str(e).lower():
                QUOTA["epuise"] = time.time()
    return None


QUOTA = {"epuise": 0.0}
