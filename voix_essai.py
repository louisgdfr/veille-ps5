"""Contrôle de la voix off : synthèse de phrases types puis transcription automatique (Whisper)."""
import reel, tts
from faster_whisper import WhisperModel
lignes = [l["voix"] for l in reel.script("Lampe sablier à projection", "Hypnotisant", ["Le sable coule et projette des ombres sur le mur"], "35,90 €")]
lignes += ["Et le prix ? Seulement 14,90 €.", "Écris pépite en message, j'envoie partout en France."]
m = WhisperModel("small", compute_type="int8")
for k, l in enumerate(lignes):
    d = tts.dire(l, f"v{k}.wav")
    segs, _ = m.transcribe(f"v{k}.wav", language="fr")
    print(f"{d:4.1f}s | dit : {l}\n       | entendu : {' '.join(s.text.strip() for s in segs)}")
