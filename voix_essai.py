"""Contrôle de prononciation : chaque variante est synthétisée puis transcrite (Whisper)."""
import subprocess
import numpy as np
import tts
from faster_whisper import WhisperModel
variantes = ["Une lampe sablié.", "Une lampe sabblier.", "Une lampe zablier.", "Un sablier lumineux.",
             "Une lampe Sablier.", "Une lampe sabeulier.", "Une lampe sablyé.", "Un squouichi géant.",
             "Un skouiche géant.", "Un bouk nouk.", "Une lampe en forme de sablier.", "Le sablier tourne."]
m = WhisperModel("small", compute_type="int8")
for k, l in enumerate(variantes):
    tts.dire(l, f"v{k}.wav")
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", f"v{k}.wav", "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    segs, _ = m.transcribe(np.frombuffer(raw, np.int16).astype(np.float32) / 32768, language="fr")
    print(f"ÉCRIT : {l:38} | ENTENDU : {' '.join(s.text.strip() for s in segs)}")
