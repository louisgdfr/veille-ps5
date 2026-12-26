#!/usr/bin/env bash
# Enregistre la mémoire des agents sur GitHub et récupère le nouveau code, sans jamais bloquer :
# pas de rebase (un conflit laissait le dépôt coincé), on repart toujours de la version en ligne.
ETAT="voix_ref.enc recap.json sante.json seen.json arbitrage_seen.json leboncoin_stats.json tendances_veille.json tendances_auto.json pepites_etat.json telegram_boite.json telegram_boite_pepites.json ig_token.enc ig_token_date.txt"
git rebase --abort >/dev/null 2>&1; git merge --abort >/dev/null 2>&1
git fetch -q origin main || { echo "État : GitHub injoignable"; exit 0; }
git reset -q origin/main                       # index = version en ligne, fichiers locaux intacts
for f in $ETAT; do [ -f "$f" ] && git add "$f"; done
if ! git diff --cached --quiet; then
  git -c user.name=veille-ps5 -c user.email=actions@users.noreply.github.com commit -qm "maj état" \
    && { git push -q origin HEAD:main 2>&1 | tail -2 || true; }
fi
# code à jour : tout fichier suivi autre que la mémoire reprend la version en ligne
git diff --name-only | grep -vxF -f <(printf '%s\n' $ETAT) | xargs -r git checkout -- 2>&1 | tail -2
true
