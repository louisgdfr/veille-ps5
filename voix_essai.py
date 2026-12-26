"""Contrôle de prononciation : chaque variante est synthétisée puis transcrite (Whisper)."""
import subprocess
import numpy as np
import tts
from faster_whisper import WhisperModel
variantes = ["Une lampe sablier.", "Une lampe sa-blier.", "Une lampe sabli-é.", "Une lampe en sablier.",
             "Une lampe LED.", "Une lampe lède.", "Un câble USB.", "Une lampe 3D.", "Une lampe trois dé.",
             "Un projecteur aurore boréale.", "Une peluche capybara.", "Un squishy géant.", "Un fidget.",
             "Une veilleuse galaxie.", "Un book nook.", "Le gadget TikTok.", "Un humidificateur flamme.",
             "Écris pépite en DM.", "Écris pépite en message privé."]
m = WhisperModel("small", compute_type="int8")
for k, l in enumerate(variantes):
    tts.dire(l, f"v{k}.wav")
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", f"v{k}.wav", "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    segs, _ = m.transcribe(np.frombuffer(raw, np.int16).astype(np.float32) / 32768, language="fr")
    print(f"ÉCRIT : {l:38} | ENTENDU : {' '.join(s.text.strip() for s in segs)}")
