# Faire un nouveau film

Atelier installé sur le Mac dans `~/.films_voix` (voix Qwen3-TTS et Whisper, en local).

1. Ouvrir la fiche dans le navigateur, relever l'adresse de la vidéo, regarder tous les plans.
   À écarter : texte du vendeur, marque ou personnage visible, photo de vraies personnes, image de synthèse, note sous 4,3.
2. Écrire `films/<nom>.json` (texte de 40 à 55 mots, un plan par morceau de phrase ; voir un film existant).
3. `cd ~/ps5-watcher/cloud && PATH=~/.films_voix/bin:$PATH ~/.films_voix/bin/python film.py <nom> --voix`
4. Regarder le film en entier, puis ajouter le produit à `films/catalogue.json`.

La voix vise 142 Hz : plus bas, elle devient suave (refusé). Rien d'invérifiable dans le texte.
