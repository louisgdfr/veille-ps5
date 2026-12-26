#!/usr/bin/env python3
"""
Récap du soir sur Telegram (bot PS5, le bot « général »), une fois par jour vers 21 h 30 :
alertes PS5, promos revendables, bonnes affaires Leboncoin, pépites proposées et Reels publiés, vues TikTok.

  recap.noter("ps5")            -> compte un événement du jour (appelé par les agents)
  python3 recap.py              -> envoie le récap s'il est l'heure et qu'il n'est pas déjà parti
Fichier recap.json : uniquement des compteurs (aucune donnée personnelle).
"""
import fcntl
import json
import sys
from datetime import datetime
from pathlib import Path

FICHIER = Path(__file__).resolve().parent / "recap.json"
HEURE, MINUTE = 21, 30
NOMS = {"ps5": "🎮 Alertes PS5", "revente": "💰 Promos revendables", "leboncoin": "🟠 Bonnes affaires Leboncoin",
        "leboncoin_lues": "📬 Alertes Leboncoin lues", "pepites_prop": "💎 Pépites proposées",
        "pepites_reel": "🎬 Reels publiés"}


def _maj(fn):
    FICHIER.touch(exist_ok=True)
    with open(FICHIER, "r+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)          # l'écoute Pépites et la boucle principale écrivent en même temps
        try:
            d = json.loads(f.read() or "{}")
        except ValueError:
            d = {}
        jour = datetime.now().strftime("%Y-%m-%d")
        if d.get("jour") != jour:
            d = {"jour": jour, "compteurs": {}, "envoye": d.get("envoye") if d.get("envoye") == jour else None}
        r = fn(d)
        f.seek(0)
        f.truncate()
        f.write(json.dumps(d, ensure_ascii=False))
        return r


def noter(cle: str, n: int = 1):
    try:
        _maj(lambda d: d["compteurs"].__setitem__(cle, d["compteurs"].get(cle, 0) + n))
    except Exception:
        pass                                   # le récap ne doit jamais faire échouer un agent


def texte(d: dict) -> str:
    c = d.get("compteurs", {})
    lignes = [f"🌙 Récap du {datetime.now():%d/%m}"]
    for k, nom in NOMS.items():
        lignes.append(f"{nom} : {c.get(k, 0)}")
    try:
        p = json.loads((FICHIER.parent / "pepites_etat.json").read_text())
        perf = [v.get("perf") for v in p.get("produits", {}).values() if v.get("perf")]
        if perf:
            vues = sum(x.get("vues", 0) for x in perf)
            likes = sum(x.get("likes", 0) for x in perf)
            lignes.append(f"📊 Vidéos TikTok (total) : {vues} vues · {likes} likes")
    except Exception:
        pass
    if not any(c.values()):
        lignes.append("Journée calme : rien n'a passé les filtres (c'est voulu, que du vrai bon plan).")
    return "\n".join(lignes)


def main():
    import ps5_watcher as base
    maintenant = datetime.now()
    if (maintenant.hour, maintenant.minute) < (HEURE, MINUTE) and "--force" not in sys.argv:
        return

    def preparer(d):
        if d.get("envoye") == d["jour"] and "--force" not in sys.argv:
            return None
        d["envoye"] = d["jour"]
        return texte(d)
    msg = _maj(preparer)
    if msg:
        cfg = base.load_config()
        if "--dry-run" in sys.argv:
            print(msg)
        else:
            base.send_telegram(cfg, msg)


if __name__ == "__main__":
    main()
