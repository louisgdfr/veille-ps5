#!/usr/bin/env python3
"""Garde-fou : prévient sur Telegram quand un agent échoue plusieurs fois d'affilée, puis quand il remarche.

Usage (dans la boucle du workflow) : python3 sante.py <agent> <code_retour>
"""
import json
import sys
import time

import ps5_watcher as base

FICHIER = base.BASE / "sante.json"
SEUIL = 10          # échecs consécutifs (≈ 10 minutes) avant de prévenir
NOMS = {"ps5": "Agent PS5", "arbitrage": "Agent objets pas chers", "leboncoin": "Agent Leboncoin",
        "tendances": "Veille tendances", "pepites": "Bot Pépites"}


def noter(agent: str, code: int):
    etat = base.load_json(FICHIER, {})
    a = etat.setdefault(agent, {"echecs": 0, "alerte": False})
    if code == 0:
        if a["alerte"]:
            envoyer(f"✅ {NOMS.get(agent, agent)} remarche normalement.")
        a.update(echecs=0, alerte=False, ok=time.time())
    else:
        a["echecs"] += 1
        if a["echecs"] >= SEUIL and not a["alerte"]:
            a["alerte"] = True
            envoyer(f"⚠️ {NOMS.get(agent, agent)} échoue depuis {a['echecs']} passages d'affilée. "
                    "Je reste en veille sur les autres agents ; regarde les logs GitHub si ça dure.")
    FICHIER.write_text(json.dumps(etat, indent=1), encoding="utf-8")


def envoyer(texte: str):
    try:
        cfg = base.load_config()
        if base.telegram_ok(cfg):
            base.send_telegram(cfg, texte)
        base.log("Santé : " + texte)
    except Exception as e:
        base.log(f"Santé : message impossible : {e!r}")


if __name__ == "__main__":
    noter(sys.argv[1], int(sys.argv[2]))
