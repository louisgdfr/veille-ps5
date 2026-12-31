"""Films produit : une vraie vidéo, une seule prise de voix, des coupes calées sur les mots.

Fabriqués sur le Mac (la voix y tourne en local), puis gardés prêts à publier.
  python film.py flamme        lit films/flamme.json, écrit films/flamme.mp4
  python film.py flamme --voix refait d'abord la prise de voix (mlx-audio, en local, environ 1 min)

films/<nom>.json : {"source": url ou fichier, "texte": "...", "voix": "fichier.wav", "style": "lofi",
  "plans": [{"mot": "Attends", "t": 10.0, "x": 0.5, "h": 1.0}, ...]}
  mot : premier mot du plan dans le texte (dans l'ordre) ; t : début dans la source ;
  x : centre du sujet (0 à 1) ; h : part de la hauteur gardée, depuis le haut (0.88 enlève un sous-titre du fournisseur)."""
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ICI = Path(__file__).resolve().parent
W, H, FPS = 1080, 1920, 30


def _ff():
    import shutil
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(*a):
    r = subprocess.run([_ff(), "-y", "-v", "error", *map(str, a)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[-800:])


def norme(m):
    m = unicodedata.normalize("NFKD", m.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in m if not unicodedata.combining(c)))


def caler(texte, mots_entendus):
    """Donne à chaque mot du texte écrit son instant, d'après les mots reconnus dans la voix."""
    import difflib
    texte = re.sub(r"\s+([?!:;»])", "\u2060\\1", texte).replace("« ", "«")     # la ponctuation reste collée à son mot
    ecrit = [m.replace("\u2060", " ") for m in texte.split() if norme(m)]
    a, b = [norme(m) for m in ecrit], [norme(m["word"]) for m in mots_entendus]
    t = [None] * len(a)
    for i, j, n in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(n):
            t[i + k] = (mots_entendus[j + k]["start"], mots_entendus[j + k]["end"])
    ok = sum(x is not None for x in t) / len(t)
    if ok < 0.8:
        raise RuntimeError(f"voix mal reconnue ({ok:.0%} des mots) : refaire la prise")
    connus = [i for i, x in enumerate(t) if x]
    for i, x in enumerate(t):
        if x is None:                                   # mot non reconnu : placé entre ses voisins
            g = max((c for c in connus if c < i), default=None)
            d = min((c for c in connus if c > i), default=None)
            deb = t[g][1] if g is not None else 0.0
            fin = t[d][0] if d is not None else deb + 0.3
            t[i] = (deb, max(deb + 0.05, fin))
    return list(zip(ecrit, t))


def groupes(mots):
    """Sous-titres : 1 à 4 mots, coupés à la ponctuation."""
    out, cour = [], []
    for m, (a, b) in mots:
        if cour and sum(len(x[0]) + 1 for x in cour) + len(m) > 19:      # trop long pour tenir en grand : on coupe avant
            out.append(cour)
            cour = []
        cour.append((m, a, b))
        if len(cour) >= 4 or re.search(r"[.,…?!:]\W*$", m):
            out.append(cour)
            cour = []
    return out + ([cour] if cour else [])


def sous_titre(txt, police):
    txt = re.sub(r"[.,…:]+$", "", txt).strip()
    f = ImageFont.truetype(str(police), 74)
    larg = ImageDraw.Draw(Image.new("L", (1, 1))).textlength(txt, font=f)
    if larg > W - 150:
        f = ImageFont.truetype(str(police), int(74 * (W - 150) / larg))
    im = Image.new("RGBA", (W, 200), (0, 0, 0, 0))
    ombre = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(ombre).text((W / 2, 104), txt, font=f, anchor="mm", fill=(0, 0, 0, 230), stroke_width=5, stroke_fill=(0, 0, 0, 200))
    im = Image.alpha_composite(ombre.filter(ImageFilter.GaussianBlur(7)), im)
    ImageDraw.Draw(im).text((W / 2, 100), txt, font=f, anchor="mm", fill="white", stroke_width=2, stroke_fill=(0, 0, 0, 160))
    return np.asarray(im).astype(np.float32)


def entendre(wav):
    try:
        import mlx_whisper
    except ImportError:                                # hors Mac : même modèle, sur processeur
        from faster_whisper import WhisperModel
        brut = subprocess.run([_ff(), "-v", "error", "-i", str(wav), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
        seg, _ = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8").transcribe(np.frombuffer(brut, np.float32), language="fr", word_timestamps=True)
        return [{"word": m.word, "start": m.start, "end": m.end} for s in seg for m in s.words]
    r = mlx_whisper.transcribe(str(wav), path_or_hf_repo="mlx-community/whisper-large-v3-turbo", language="fr", word_timestamps=True)
    return [m for s in r["segments"] for m in s["words"]]


def monter(spec, sortie, police=ICI / "polices" / "Montserrat-Black.ttf"):
    import wave
    import musique
    src, voix = spec["source"], ICI / "films" / spec["voix"]      # un chemin absolu reste tel quel
    mots = caler(spec["texte"], spec.get("mots") or entendre(voix))
    with wave.open(str(voix)) as w:
        duree = w.getnframes() / w.getframerate() + 0.7
    # 1) début de chaque plan = instant de son mot (cherché dans l'ordre)
    debuts, k = [], 0
    for p in spec["plans"]:
        while k < len(mots) and norme(mots[k][0]) != norme(p["mot"]):
            k += 1
        if k == len(mots):
            raise RuntimeError(f"mot de plan introuvable dans l'ordre : {p['mot']}")
        debuts.append(max(0.0, mots[k][1][0] - 0.08))
        k += 1
    debuts[0] = 0.0
    fins = debuts[1:] + [duree]
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        n_total = round(duree * FPS)
        out = subprocess.Popen([_ff(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                                "-i", "-", "-c:v", "libx264", "-crf", "21", "-maxrate", "9M", "-bufsize", "18M", "-preset", "medium", "-pix_fmt", "yuv420p", str(d / "v.mp4")],
                               stdin=subprocess.PIPE)
        st = [(g[0][1], g[-1][2], sous_titre(" ".join(x[0] for x in g), police)) for g in groupes(mots)]
        st = [(a, min(b + 0.25, st[i + 1][0]) if i + 1 < len(st) else b + 0.4, im) for i, (a, b, im) in enumerate(st)]
        n = 0
        for p, a, b in zip(spec["plans"], debuts, fins):
            nb = round(b * FPS) - round(a * FPS)
            h, v = p.get("h", 1.0), p.get("vitesse", 1.0)
            vf = (f"crop='min(iw,ih*{h}*9/16)':'ih*{h}':'max(0,min(iw-ow,iw*{p.get('x', 0.5)}-ow/2))':0,setpts=(PTS-STARTPTS)/{v},fps={FPS},"
                  f"scale={W}:{H}:flags=lanczos,unsharp=5:5:0.7,eq=contrast=1.05:saturation=1.08,noise=alls=2:allf=t")
            dec = subprocess.run([_ff(), "-v", "error", "-ss", str(p["t"]), "-t", str(nb / FPS * v + 0.2), "-i", src, "-an", "-vf", vf,
                                  "-frames:v", str(nb), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
            img = np.frombuffer(dec.stdout, np.uint8).reshape(-1, H, W, 3)
            if len(img) < nb * 0.9:
                raise RuntimeError(f"plan trop court à {p['t']} s : {len(img)}/{nb} images")
            for i in range(nb):
                f, t = img[min(i, len(img) - 1)], n / FPS
                for x0, x1, im in st:
                    if x0 <= t < x1:
                        f = f.copy()
                        z = f[1270:1470].astype(np.float32)
                        al = im[:, :, 3:] / 255 * min(1.0, (t - x0) / 0.07 + 0.3)
                        f[1270:1470] = (z * (1 - al) + im[:, :, :3] * al).astype(np.uint8)
                        break
                out.stdin.write(f.tobytes())
                n += 1
        out.stdin.close()
        if out.wait():
            raise RuntimeError("encodage vidéo raté")
        # 2) son : la voix devant, la musique très bas et baissée sous la voix
        musique.composer(str(d / "m.wav"), duree + 1, spec.get("style", "lofi"), spec.get("graine", 7))
        _run("-i", d / "v.mp4", "-i", voix, "-i", d / "m.wav", "-filter_complex",
             "[1:a]highpass=f=75,equalizer=f=3200:t=q:w=1:g=2,acompressor=threshold=-20dB:ratio=2.5:attack=8:release=120,"
             "loudnorm=I=-15:TP=-1.5,aresample=48000,apad,asplit[v][c];[2:a]volume=0.20,aresample=48000[m];"
             "[m][c]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=350[mb];[v][mb]amix=2:normalize=0,alimiter=limit=0.95[a]",
             "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-t", f"{n_total / FPS:.2f}", "-movflags", "+faststart", sortie)
    return duree


VOIX = ("Jeune homme français de 22 ans, voix claire et franche, timbre médium, bien projetée, ton enjoué et direct comme un créateur "
        "de vidéos courtes qui montre un truc cool à ses potes. Débit rapide et naturel. Jamais chuchoté, jamais suave, sans souffle dans la voix.")
HAUTEUR = 142          # Hz : la hauteur validée ; plus bas = suave, plus haut = enfantin


def hauteur(a, sr):
    """Hauteur médiane de la voix, en Hz."""
    n, h = int(.04 * sr), int(.02 * sr)
    blocs = [a[i:i + n] - a[i:i + n].mean() for i in range(0, len(a) - n, h)]
    fort = max(np.sqrt((x ** 2).mean()) for x in blocs) * .12
    lo, hi, out = sr // 350, sr // 75, []
    for x in blocs:
        if np.sqrt((x ** 2).mean()) >= fort:
            r = np.correlate(x, x, "full")[n - 1:]
            k = lo + int(r[lo:hi].argmax())
            if r[k] > .5 * r[0]:
                out.append(sr / k)
    return float(np.median(out))


def _moteur_voix():
    """La même voix partout : mlx sur le Mac, PyTorch sur processeur ailleurs (environ 5 s de calcul par seconde de voix)."""
    try:
        from mlx_audio.tts.utils import load
        m = load("mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit")
        return lambda t: np.concatenate([np.array(r.audio) for r in m.generate(text=t, instruct=VOIX, lang_code="french", temperature=0.8)]), m.sample_rate
    except ImportError:
        import torch
        from qwen_tts import Qwen3TTSModel
        m = Qwen3TTSModel.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", device_map="cpu", dtype=torch.bfloat16)
        return lambda t: np.asarray(m.generate_voice_design(text=t, language="French", instruct=VOIX, temperature=0.8)[0][0], dtype=np.float32), 24000


def dire(texte, wav, prises=14):
    """Plusieurs prises d'un seul souffle ; on garde celle dont la hauteur est la plus proche de la voix validée."""
    import soundfile as sf
    generer, sr = _moteur_voix()
    essais = []
    for _ in range(prises):
        a = generer(texte)
        essais.append((abs(hauteur(a, sr) - HAUTEUR), a))
        print(f"  prise : {hauteur(a, sr):.0f} Hz, {len(a) / sr:.1f} s", flush=True)
        if essais[-1][0] < 10:
            break
    a = min(essais, key=lambda e: e[0])[1]
    fort = np.flatnonzero(np.abs(a) > 0.006)
    sf.write(str(wav), a[max(0, fort[0] - 1200):fort[-1] + 2400], sr, subtype="PCM_16")


if __name__ == "__main__":
    f = ICI / "films" / f"{sys.argv[1]}.json"
    if "--voix" in sys.argv:
        dire(json.loads(f.read_text())["texte"], f.with_suffix(".wav"))
    print(round(monter(json.loads(f.read_text()), f.with_suffix(".mp4")), 1), "s")
