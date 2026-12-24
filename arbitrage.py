#!/usr/bin/env python3
"""
Agent d'arbitrage : repère sur Dealabs les produits NEUFS vendus nettement sous leur
prix habituel, estime ce qu'ils se revendraient sur Leboncoin / Vinted, et prévient
sur Telegram quand la marge estimée vaut le coup.

N'achète et ne vend RIEN : il signale, tu décides.

Source : pages « nouveaux deals » de Dealabs (autorisées par leur robots.txt),
lues au plus toutes les 3 minutes. Chaque deal y donne son prix, son « prix habituel »
(nextBestPrice), sa température (popularité), le marchand et s'il a expiré.

Usage :
  python3 arbitrage.py            # une passe (alertes Telegram)
  python3 arbitrage.py --dry-run  # affiche ce qui serait signalé, sans rien envoyer
"""
import html
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

import ps5_watcher as base   # fetch, log, Telegram, config, marchands fiables

STATE = base.BASE / "arbitrage_seen.json"
# (adresse, site, hôtes marchands acceptés : None = tous)
PAGES = [
    ("https://www.dealabs.com/nouveaux", "https://www.dealabs.com", None),
    ("https://www.dealabs.com/nouveaux?page=2", "https://www.dealabs.com", None),
    # mydealz (Allemagne) : uniquement Amazon.de, qui livre en France
    ("https://www.mydealz.de/new", "https://www.mydealz.de", ("amazon.de",)),
]

# Règles (modifiables) ---------------------------------------------------------
PRIX_MIN, PRIX_MAX = 15, 300          # budget par article
MARGE_MIN_EUR, MARGE_MIN_PCT = 20, 0.30

# Part du prix habituel qu'on récupère en revendant NEUF sur Leboncoin/Vinted,
# par catégorie Dealabs (estimations prudentes : un acheteur d'occasion veut une remise).
COEF = {
    "consoles-jeux-video": 0.75, "high-tech": 0.72, "famille-enfants": 0.72,
    "jardin-bricolage": 0.70, "maison-habitat": 0.60, "sports-plein-air": 0.60,
    "culture-divertissement": 0.60, "auto-moto": 0.60, "mode-accessoires": 0.50,
}
COEF_DEFAUT = 0.55
BONUS_MARQUES = {   # marques qui se revendent bien et vite
    "lego": 0.85, "apple": 0.82, "airpods": 0.82, "ipad": 0.82, "nintendo": 0.80,
    "playstation": 0.78, "dualsense": 0.78, "makita": 0.78, "dewalt": 0.78, "milwaukee": 0.78,
    "bosch pro": 0.75, "dyson": 0.75, "sony wh": 0.75, "sony wf": 0.75, "garmin": 0.75,
    "gopro": 0.75, "kitchenaid": 0.72, "pokemon": 0.80, "pokémon": 0.80, "steam deck": 0.80,
}
GROUPES_EXCLUS = {"voyages", "epicerie-courses-supermarches", "services-divers", "gratuit",
                  "sante-et-cosmetiques"}
HOTES_DEMAT = ("store.playstation.com", "xbox.com", "nintendo.com", "steampowered.com",
               "epicgames.com", "gog.com", "humblebundle.com", "orange.fr", "sosh.fr")
MOTS_EXCLUS = [  # impossible ou risqué à revendre, ou trop encombrant sans voiture
    "dematerialise", "abonnement", "e-carte", "carte cadeau", "code promo", "steam",
    "reconditionn", "occasion", "vendeur tiers", "remboursé", "bon d'achat", "% sur",
    "table", "canape", "armoire", "abri", "lave-linge", "lave-vaisselle", "refrigerateur",
    "congelateur", "matelas", "sapin", "tondeuse", "barbecue", "meuble", "lit ", "cuisiniere",
    "tailles", "taille ",
    # mydealz (allemand)
    "download", "gutschein", "abo ", "abonnement", "kindle", "prime video", "gebraucht",
    "refurbished", "generalüberholt", "marketplace", "größe",
]
MARCHANDS_EN_PLUS = {"decathlon", "ikea", "lidl", "apple", "nike", "adidas", "foot locker",
                     "zalando", "king jouet", "joueclub", "la grande recre", "fixami",
                     "manomano", "leroy merlin", "castorama", "nintendo", "lego"}

# ------------------------------------------------------------------------------

def cards(page_html: str) -> list[dict]:
    out = []
    for blob in re.findall(r"data-vue3='([^']+)'", page_html):
        try:
            d = json.loads(html.unescape(blob))
        except Exception:
            continue
        t = (d.get("props") or {}).get("thread")
        if isinstance(t, dict) and t.get("threadId"):
            out.append(t)
    return out

def fiable(t: dict) -> bool:
    m = base.norm((t.get("merchant") or {}).get("merchantName") or t.get("linkHost") or "")
    return base.is_trusted(m) or any(x in m for x in MARCHANDS_EN_PLUS)

def evaluer(t: dict, site: str = "https://www.dealabs.com", hotes: tuple | None = None) -> dict | None:
    """Renvoie l'opportunité chiffrée, ou None si le deal ne vaut pas une alerte."""
    if t.get("type") != "Deal" or t.get("isExpired") or t.get("isGone"):
        return None
    prix, ref = t.get("price"), t.get("nextBestPrice")
    if not prix or not ref or not (PRIX_MIN <= prix <= PRIX_MAX) or ref <= prix:
        return None
    groupe = (t.get("mainGroup") or {}).get("threadGroupUrlName", "")
    titre = t.get("title", "")
    tn = base.norm(titre)
    hote = (t.get("linkHost") or "").lower()
    if hotes and not any(hote == h or hote.endswith("." + h) for h in hotes):
        return None
    if groupe in GROUPES_EXCLUS or any(h in hote for h in HOTES_DEMAT):
        return None
    # \b : « table » ne doit pas exclure « portable »
    if any(re.search(r"\b" + re.escape(base.norm(m)), tn) for m in MOTS_EXCLUS) or not fiable(t):
        return None
    coef = COEF.get(groupe, COEF_DEFAUT)
    for marque, c in BONUS_MARQUES.items():
        if base.norm(marque) in tn:
            coef = max(coef, c)
    revente = coef * ref
    port = 0 if (t.get("shipping") or {}).get("isFree") else float((t.get("shipping") or {}).get("price") or 0)
    marge = revente - prix - port
    if marge < MARGE_MIN_EUR or marge / (prix + port) < MARGE_MIN_PCT:
        return None
    return {
        "id": ("md-" if "mydealz" in site else "") + str(t["threadId"]), "titre": titre, "prix": prix, "ref": ref, "port": port,
        "revente": revente, "marge": marge, "roi": marge / (prix + port),
        "remise": 1 - prix / ref, "temp": t.get("temperature") or 0,
        "marchand": (t.get("merchant") or {}).get("merchantName") or hote,
        "local": bool(t.get("isLocal")), "groupe": groupe,
        "url": f"{site}/{'bons-plans' if 'dealabs' in site else 'deals'}/{t.get('titleSlug', 'deal')}-{t['threadId']}",
        "site": "mydealz 🇩🇪" if "mydealz" in site else "Dealabs",
    }

def recherche(titre: str) -> str:
    """Mots-clés courts pour vérifier les prix d'occasion (marque + modèle)."""
    t = re.sub(r"\[.*?\]|\(.*?\)", " ", titre)
    t = re.split(r" - | – |,", t)[0]
    return " ".join(t.split()[:6])

def message(o: dict) -> str:
    q = urllib.parse.quote(recherche(o["titre"]))
    alerte = "🚨 ERREUR DE PRIX probable ! " if o["remise"] >= 0.70 else ""
    lignes = [
        f"💰 {alerte}Revente possible : +{o['marge']:.0f} € estimés (+{o['roi'] * 100:.0f} %)",
        o["titre"][:110],
        f"🏷️ {o['prix']:.2f} € chez {o['marchand']}"
        + (f" + {o['port']:.2f} € de port" if o["port"] else "")
        + f" (habituel {o['ref']:.0f} €, −{o['remise'] * 100:.0f} %)",
        f"📈 Revente estimée neuf : ~{o['revente']:.0f} € sur Leboncoin / Vinted",
        f"🔥 Popularité {o['site']} : {o['temp']:.0f}°" + (" · offre en magasin" if o["local"] else ""),
    ]
    return "\n".join(lignes)

def boutons(o: dict) -> list:
    q = urllib.parse.quote(recherche(o["titre"]))
    return [(f"🛒 Voir le deal ({o['marchand']})", o["url"]),
            ("🔎 Prix sur Leboncoin", f"https://www.leboncoin.fr/recherche?text={q}"),
            ("🔎 Prix sur Vinted", f"https://www.vinted.fr/catalog?search_text={q}")]

def main():
    dry = "--dry-run" in sys.argv
    cfg = base.load_config()
    tg = cfg.get("telegram") or {}
    seen = base.load_json(STATE, {})
    found = {}
    for url, site, hotes in PAGES:
        try:
            for t in cards(base.fetch(url)):
                o = evaluer(t, site, hotes)
                if o:
                    found[o["id"]] = o
        except Exception as e:
            base.log(f"Arbitrage : lecture {url} impossible : {e!r}")
        time.sleep(2)
    new = [o for o in found.values() if o["id"] not in seen]
    for o in sorted(new, key=lambda o: -o["marge"]):
        msg = message(o)
        if dry or not (tg.get("token") and tg.get("chat_id")):
            print(msg, "\n")
            continue
        try:
            base.send_telegram(cfg, msg, boutons(o))
            seen[o["id"]] = time.time()
            base.log(f"Arbitrage signalé : +{o['marge']:.0f} € · {o['titre'][:60]}")
        except Exception as e:
            base.log(f"Arbitrage non envoyé : {e!r}")
    if not new:
        base.log(f"Arbitrage : rien de nouveau ({len(found)} opportunité(s) déjà signalée(s)).")
    if not dry:
        cutoff = time.time() - 14 * 86400
        STATE.write_text(json.dumps({k: v for k, v in seen.items() if v > cutoff}, indent=1),
                         encoding="utf-8")

if __name__ == "__main__":
    main()
