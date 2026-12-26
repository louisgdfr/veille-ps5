"""
Voix off française gratuite et hors ligne (Piper, open source) : aucune donnée ne quitte la machine.

  dire("Attends, regarde ce truc.", "sortie.wav") -> durée en secondes
La voix est téléchargée une fois depuis le dépôt officiel des voix Piper, puis gardée dans voix/.
"""
import re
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
