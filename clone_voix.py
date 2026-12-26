"""
Voix clonée (Chatterbox multilingue, Resemble AI, licence MIT) : lancé dans un environnement Python à part
(ses dépendances sont incompatibles avec celles du montage). Le modèle ajoute son filigrane audio invisible.

  python clone_voix.py reference.wav dossier_sortie "phrase 1" "phrase 2" ...
  -> dossier_sortie/c0.wav, c1.wav ... (PCM 16 bits), une ligne « OK i durée » par phrase
"""
import sys
import time

import torch
import torchaudio
from chatterbox.mtl_tts import ChatterboxMultilingualTTS


def main():
    ref, dossier, phrases = sys.argv[1], sys.argv[2], sys.argv[3:]
    torch.set_num_threads(max(1, torch.get_num_threads()))
    t = time.time()
    m = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    print("modèle chargé en", round(time.time() - t), "s", flush=True)
    for i, p in enumerate(phrases):
        t = time.time()
        # exagération modérée : ton vivant de créateur, sans surjouer
        w = m.generate(p, language_id="fr", audio_prompt_path=ref, exaggeration=0.55, cfg_weight=0.5)
        torchaudio.save(f"{dossier}/c{i}.wav", w, m.sr, encoding="PCM_S", bits_per_sample=16)
        print("OK", i, round(w.shape[-1] / m.sr, 2), "en", round(time.time() - t, 1), "s", flush=True)


if __name__ == "__main__":
    main()
