#!/usr/bin/env python3
"""
Veille des tendances : repère en permanence ce qui buzze, pour la veille et pour Instagram.

Sources publiques, lues au plus toutes les 30 minutes :
  - Dealabs : page « hot » et pages thématiques (autorisées par leur robots.txt) ; la
    température d'un deal mesure l'engouement des acheteurs ;
  - Google Trends : flux RSS public des recherches qui montent en France.

Chaque passage met à jour l'historique de buzz par produit. Une fois par jour (19 h),
un résumé part sur Telegram : ce qui monte, et les produits qui buzzent mais ne sont pas
encore dans la liste des 1000 (ajoutés à tendances_auto.json, donc reconnus ensuite).

Usage : python3 tendances_agent.py [--dry-run] [--resume]
"""
import html
import json
import re
import sys
import time
from datetime import datetime

import ps5_watcher as base
import comparables as comp
from arbitrage import cards, recherche

ETAT = base.BASE / "tendances_veille.json"
AUTO = base.BASE / "tendances_auto.json"
PAGES = [
    "https://www.dealabs.com/hot",
    "https://www.dealabs.com/groupe/high-tech",
    "https://www.dealabs.com/groupe/consoles-jeux-video",
    "https://www.dealabs.com/groupe/mode-accessoires",
    "https://www.dealabs.com/groupe/jeux-jouets",
    "https://www.dealabs.com/groupe/lego",
    "https://www.dealabs.com/groupe/pokemon",
]
TRENDS = "https://trends.google.com/trending/rss?geo=FR"
INTERVALLE = 30 * 60
HEURE_RESUME = 19
TEMP_MIN = 150          # deal « chaud »
TEMP_NOUVEAU = 600      # assez chaud pour entrer dans la liste
EXCLUS = re.compile(r"\b(abonnement|forfait|carte cadeau|code promo|dematerialise|steam|epic games|google|gemini|"
                    r"youtube|netflix|spotify|deezer|prime|gratuit|offert|offerte|mois|pass|theme|reduction|"
                    r"remise|achete|achetee|avantage|carte|selection|paires?|chaussettes|multiprise|cle usb|"
                    r"disque dur|ssd|chargeur|cable|batterie externe|adaptateur|tondeuse|rasoir|pantoufles|"
                    r"enfant|bebe|credit|assurance|electricite|essence|voyage|hotel|vol |courses|lessive|couches|"
                    r"imprimante|cartouche|pneu|outil|perceuse|visseuse|aspirateur|lave|frigo|four|"
                    r"fire tv|echo|alexa|reveil|ampoule|prise|routeur|box|parkside|kiprun|esmara|heattech|"
                    r"t ?shirts?|fois|jusqu|polo|maquette|coloriage|jeu societe|jeu de societe|sachet)\b")
MOTS_PRODUIT = re.compile(r"\b(console|sneakers?|basket|iphone|samsung|galaxy|airpods|switch|ps5|playstation|xbox|"
                          r"lego|pokemon|labubu|pop mart|nike|adidas|jordan|dyson|lampe|montre|casque|sortie|"
                          r"precommande|rupture|collector|edition limitee|drop)\b")


def lire_dealabs() -> list[dict]:
    vus, out = set(), []
    for url in PAGES:
        try:
            page = base.fetch(url)
        except Exception as e:
            base.log(f"Tendances : {url} illisible : {e!r}")
            continue
        for t in cards(page):
            tid = t.get("threadId")
            if tid in vus or t.get("isExpired") or t.get("type") != "Deal":
                continue
            vus.add(tid)
            titre = t.get("title") or ""
            tn = comp.norm(titre)
            if EXCLUS.search(tn) or re.match(r"\d", tn) or (t.get("temperature") or 0) < TEMP_MIN:
                continue
            out.append({"titre": titre, "temp": round(t.get("temperature") or 0), "prix": t.get("price"),
                        "url": f"https://www.dealabs.com/bons-plans/{t.get('titleSlug', 'deal')}-{tid}",
                        "modele": comp.modele(titre)})
        time.sleep(3)
    return out


def lire_trends() -> list[str]:
    try:
        x = base.fetch(TRENDS)
    except Exception as e:
        base.log(f"Tendances : Google Trends illisible : {e!r}")
        return []
    titres = [html.unescape(t) for t in re.findall(r"<item>\s*<title>(.*?)</title>", x, re.S)]
    return [t for t in titres if comp.modele(t) or MOTS_PRODUIT.search(comp.norm(t))]


def nom_court(titre: str) -> str:
    """« Console Nintendo Switch 2 + Mario Kart World (Via ...) » -> « nintendo switch 2 mario »."""
    q = comp.norm(recherche(titre))
    q = re.sub(r"\b(console|pack|lot|de|du|des|la|le|les|pour|avec|et|en|a|edition|version|neuf|neuve)\b", " ", q)
    return " ".join(q.split()[:4])


def passage(dry: bool, resume_force: bool):
    etat = base.load_json(ETAT, {"dernier": 0, "resume": "", "buzz": {}, "trends": {}})
    maintenant = time.time()
    if not dry and not resume_force and maintenant - etat.get("dernier", 0) < INTERVALLE:
        return
    deals = lire_dealabs()
    trends = lire_trends()
    jour = datetime.now().strftime("%Y-%m-%d")
    buzz = etat.setdefault("buzz", {})
    for d in deals:
        cle = d["modele"] or nom_court(d["titre"])
        b = buzz.setdefault(cle, {"max": 0, "jours": [], "dernier": "", "url": ""})
        if d["temp"] >= b["max"]:
            b.update(max=d["temp"], dernier=d["titre"][:100], url=d["url"])
        if jour not in b["jours"]:
            b["jours"] = (b["jours"] + [jour])[-14:]
        b["connu"] = bool(d["modele"])
    for t in trends:
        etat.setdefault("trends", {}).setdefault(jour, [])
        if t not in etat["trends"][jour]:
            etat["trends"][jour].append(t)
    etat["trends"] = dict(sorted(etat["trends"].items())[-14:])
    # oubli des produits qui ne buzzent plus depuis 14 jours
    limite = datetime.fromtimestamp(maintenant - 14 * 86400).strftime("%Y-%m-%d")
    etat["buzz"] = {k: v for k, v in buzz.items() if v["jours"] and v["jours"][-1] >= limite}
    # nouveaux produits très chauds : ajoutés à la veille
    auto = base.load_json(AUTO, {"_": "Produits ajoutés automatiquement : très chauds sur Dealabs, absents des 1000.",
                                 "produits": []})
    deja = {p["q"] for p in auto["produits"]}
    nouveaux = []
    for cle, b in etat["buzz"].items():
        if not b.get("connu") and b["max"] >= TEMP_NOUVEAU and cle not in deja and len(cle.split()) >= 2:
            auto["produits"].append({"q": cle, "vet": False, "cat": "auto", "src": "dealabs", "score": 4,
                                     "emergent": True, "ajoute": jour})
            nouveaux.append(cle)
    etat["dernier"] = maintenant
    base.log(f"Tendances : {len(deals)} deal(s) chaud(s), {len(trends)} recherche(s) produit, "
             f"{len(nouveaux)} nouveau(x) produit(s).")
    if not dry:
        base.BASE.joinpath(AUTO.name).write_text(json.dumps(auto, ensure_ascii=False, indent=0))
    # résumé quotidien
    if resume_force or dry or (datetime.now().hour >= HEURE_RESUME and etat.get("resume") != jour):
        top = sorted(etat["buzz"].items(), key=lambda kv: (-(kv[1]["jours"][-1] == jour), -kv[1]["max"]))[:10]
        lignes = ["🔥 Ce qui buzze aujourd'hui (Dealabs + Google)"]
        for cle, b in top:
            lignes.append(f"• {cle} — {b['max']}°" + (" 🆕" if not b.get("connu") else "")
                          + (f" · {len(b['jours'])} j de suite" if len(b["jours"]) > 1 else ""))
        if etat["trends"].get(jour):
            lignes.append("🔎 Recherches Google qui montent : " + ", ".join(etat["trends"][jour][:8]))
        if nouveaux:
            lignes.append("🆕 Ajoutés à la veille : " + ", ".join(nouveaux))
        lignes.append("💡 Idée de post : le n°1 de la liste en Reel « tout le monde le cherche ».")
        msg = "\n".join(lignes)
        if dry or not base.telegram_ok(base.load_config(), "revente"):
            print(msg)
        else:
            base.send_telegram(base.load_config(), msg, canal="revente")
            etat["resume"] = jour
    if not dry:
        ETAT.write_text(json.dumps(etat, ensure_ascii=False, indent=0))


if __name__ == "__main__":
    passage("--dry-run" in sys.argv, "--resume" in sys.argv)
