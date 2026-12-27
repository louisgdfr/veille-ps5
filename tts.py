"""
Voix off française gratuite et hors ligne (Piper, open source) : aucune donnée ne quitte la machine.

  dire("Attends, regarde ce truc.", "sortie.wav") -> durée en secondes
La voix est téléchargée une fois depuis le dépôt officiel des voix Piper, puis gardée dans voix/.
"""
import re
import shutil
import subprocess
import sys
import urllib.request
import wave
from pathlib import Path

DOSSIER = Path(__file__).resolve().parent / "voix"
VOIX = "fr_FR-siwis-medium"
URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/siwis/medium/"
VITESSE = 0.88          # < 1 : un peu plus rapide, ton « TikTok »
_voix = None


def _modele() -> Path:
    DOSSIER.mkdir(exist_ok=True)
    m = DOSSIER / f"{VOIX}.onnx"
    for f in (m, Path(str(m) + ".json")):
        if not f.exists() or f.stat().st_size < 100:
            urllib.request.urlretrieve(URL + f.name + "?download=true", f)
    return m


# Mots que la voix Piper prononce mal (vérifié par transcription Whisper) : orthographe phonétique,
# pour la voix seulement (les sous-titres gardent la vraie orthographe).
PHONETIQUE = {r"\bsabliers?\b": "sablié", r"\bsquishys?\b": "squouichi", r"\bbook nook\b": "bouk nouk",
              r"\ben DM\b": "en message privé", r"\bDM\b": "message privé"}


def prononcable(texte: str) -> str:
    """« 24,90 € » -> « 24 euros 90 », sans émojis ni symboles."""
    for motif, dit in PHONETIQUE.items():
        texte = re.sub(motif, dit, texte, flags=re.I)
    t = re.sub(r"(\d+),(\d{2})\s*€", lambda m: f"{m.group(1)} euros {m.group(2)}", texte)
    t = re.sub(r"(\d+)\s*€", r"\1 euros", t)
    t = t.replace("PÉPITE", "pépite").replace("%", " pour cent")
    return re.sub(r"[^\w\s,.;:!?'’«»\-àâäéèêëîïôöùûüçœÀÂÉÈÊÎÔÙÛÇ]", " ", t).strip()


def dire(texte: str, sortie: str) -> float:
    global _voix
    texte = prononcable(texte)
    modele = _modele()
    try:
        from piper import PiperVoice
        if _voix is None:
            _voix = PiperVoice.load(str(modele))
        with wave.open(sortie, "wb") as w:
            try:
                from piper import SynthesisConfig          # piper-tts ≥ 1.3
                _voix.synthesize_wav(texte, w, syn_config=SynthesisConfig(length_scale=VITESSE))
            except ImportError:
                _voix.synthesize(texte, w, length_scale=VITESSE)   # piper-tts 1.2
    except ImportError:
        subprocess.run([sys.executable, "-m", "piper", "-m", str(modele), "-f", sortie,
                        "--length-scale", str(VITESSE)], input=texte, text=True, check=True)
    with wave.open(sortie) as w:
        return w.getnframes() / w.getframerate()


if __name__ == "__main__":
    print(dire(" ".join(sys.argv[2:]) or "Attends, t'as déjà vu ce truc ?", sys.argv[1] if len(sys.argv) > 1 else "test.wav"))


# ---------------------------------------------------------------- voix clonée (ta vraie voix)
# La référence (ton message vocal) est CHIFFRÉE dans voix_ref.enc (AES-256, clé = secret IG_CLE) :
# le dépôt public ne contient jamais ta voix en clair. Mode choisi dans pepites_etat.json (« voix »).
ICI = Path(__file__).resolve().parent
REF_ENC = ICI / "voix_ref.enc"
VENV_CLONE = Path.home() / ".voix_clone"


def _openssl(args: list, entree: bytes) -> bytes:
    import os
    if not os.environ.get("IG_CLE"):
        raise RuntimeError("clé IG_CLE absente")
    return subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", *args, "-pass", "env:IG_CLE"],
                          input=entree, capture_output=True, check=True).stdout


def enregistrer_reference(audio: str):
    """Message vocal Telegram (.oga/.ogg/.mp3…) -> 20 s max, chiffré dans voix_ref.enc."""
    sortie = Path(audio).with_suffix(".ref.ogg")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", audio, "-t", "20", "-ac", "1", "-ar", "24000",
                    "-af", "highpass=f=70,loudnorm=I=-18", "-c:a", "libopus", "-b:a", "48k", str(sortie)], check=True)
    REF_ENC.write_bytes(_openssl(["-a"], sortie.read_bytes()))


def _reference(dossier: Path) -> str | None:
    if not REF_ENC.exists():
        return None
    ogg = dossier / "ref.ogg"
    ogg.write_bytes(_openssl(["-d", "-a"], REF_ENC.read_bytes()))
    wav = dossier / "ref.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(ogg), "-ac", "1", "-ar", "24000", str(wav)], check=True)
    return str(wav)


def _venv_clone() -> str:
    """Environnement Python séparé pour Chatterbox (installé une fois par machine, ~2 min)."""
    py = VENV_CLONE / "bin" / "python"
    if py.exists():
        return str(py)
    subprocess.run([sys.executable, "-m", "venv", str(VENV_CLONE)], check=True)
    subprocess.run([str(py), "-m", "pip", "install", "-q", "--extra-index-url", "https://download.pytorch.org/whl/cpu",
                    "chatterbox-tts", "setuptools<81"], check=True, timeout=1200)
    return str(py)


def decaler(wav: str, demi_tons: float):
    """Modifie un peu la voix : hauteur décalée (en demi-tons), durée inchangée."""
    if abs(demi_tons) < 0.05:
        return
    with wave.open(wav) as w:
        sr = w.getframerate()
    r = 2 ** (demi_tons / 12)
    tmp = wav + ".tmp.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", wav, "-af",
                    f"asetrate={int(sr * r)},aresample={sr},atempo={1 / r:.5f}", "-c:a", "pcm_s16le", tmp], check=True)
    Path(tmp).replace(wav)


# Voix neuronales Microsoft (service de lecture à voix haute d'Edge, gratuit, sans clé) : bien plus
# naturelles que Piper (souffle, intonation de conversation). Rémy = homme, Vivienne = femme.
VOIX_NATURELLES = {"homme": "fr-FR-RemyMultilingualNeural", "femme": "fr-FR-VivienneMultilingualNeural"}


def dire_naturel(texte: str, sortie: str, voix: str = "homme", vitesse: str = "+7%") -> float:
    import asyncio
    import edge_tts
    mp3 = sortie + ".mp3"

    async def _go():
        await edge_tts.Communicate(texte, VOIX_NATURELLES.get(voix, voix), rate=vitesse).save(mp3)
    for essai in range(3):
        try:
            asyncio.run(_go())
            break
        except Exception:
            if essai == 2:
                raise
            import time
            time.sleep(2 + 3 * essai)
    ff = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run([ff, "-y", "-loglevel", "error", "-i", mp3, "-af",
                    "silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
                    "silenceremove=start_periods=1:start_threshold=-50dB,areverse",
                    "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", sortie], check=True)
    Path(mp3).unlink(missing_ok=True)
    with wave.open(sortie) as w:
        return w.getnframes() / w.getframerate()


def dire_tout(textes: list[str], dossier: str, mode: str = "naturelle", log=print, hauteur: float = 0.0,
              genre: str = "homme") -> list[tuple[str, float]]:
    """Toutes les phrases d'un Reel -> [(wav, durée)]. mode « naturelle » (défaut) : voix neuronale
    Microsoft ; « clone » : ta voix ; « piper » : synthèse hors ligne (secours en cas d'échec)."""
    d = Path(dossier)
    if mode == "naturelle":
        try:
            out = [(str(d / f"n{i}.wav"), dire_naturel(t, str(d / f"n{i}.wav"), genre)) for i, t in enumerate(textes)]
            if hauteur:
                for f, _ in out:
                    decaler(f, hauteur)
            log(f"Voix naturelle ({genre}) : {len(out)} phrases.")
            return out
        except Exception as e:
            log(f"Voix naturelle impossible, voix de synthèse à la place : {e!r}"[:400])
    if mode == "clone":
        try:
            ref = _reference(d)
            if not ref:
                raise RuntimeError("aucune voix de référence enregistrée")
            py = _venv_clone()
            r = subprocess.run([py, str(ICI / "clone_voix.py"), ref, str(d), *[prononcable(t) for t in textes]],
                               capture_output=True, text=True, timeout=1500)
            if r.returncode:
                raise RuntimeError(r.stderr[-600:])
            out = []
            for i in range(len(textes)):
                f = str(d / f"c{i}.wav")
                decaler(f, hauteur)
                with wave.open(f) as w:
                    out.append((f, w.getnframes() / w.getframerate()))
            log(f"Voix clonée : {len(out)} phrases.")
            return out
        except Exception as e:
            log(f"Voix clonée impossible, voix de synthèse à la place : {e!r}"[:400])
    return [(str(d / f"v{i}.wav"), dire(t, str(d / f"v{i}.wav"))) for i, t in enumerate(textes)]
