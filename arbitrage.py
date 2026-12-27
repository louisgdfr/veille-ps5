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
import comparables as comp
from leboncoin_agent import h

STATE = base.BASE / "arbitrage_seen.json"
# (adresse, site, hôtes marchands acceptés : None = tous)
PAGES = [
    ("https://www.dealabs.com/nouveaux", "https://www.dealabs.com", None),
    ("https://www.dealabs.com/nouveaux?page=2", "https://www.dealabs.com", None),
    ("https://www.dealabs.com/nouveaux?page=3", "https://www.dealabs.com", None),
    # pages thématiques où se trouvent les produits les plus revendables
    ("https://www.dealabs.com/groupe/consoles-jeux-video", "https://www.dealabs.com", None),
    ("https://www.dealabs.com/groupe/high-tech", "https://www.dealabs.com", None),
    ("https://www.dealabs.com/groupe/smartphones", "https://www.dealabs.com", None),
    ("https://www.dealabs.com/groupe/mode-accessoires", "https://www.dealabs.com", None),
    # mydealz (Allemagne) : uniquement Amazon.de, qui livre en France
    ("https://www.mydealz.de/new", "https://www.mydealz.de", ("amazon.de",)),
    # pages thématiques : les produits qui se revendent au-dessus du prix neuf
    ("https://www.dealabs.com/groupe/pokemon", "https://www.dealabs.com", None),
    ("https://www.dealabs.com/groupe/lego", "https://www.dealabs.com", None),
]
# rayons high-tech en plus, lus à tour de rôle (2 par passage) pour ne pas charger Dealabs
ROTATION = [("https://www.dealabs.com/groupe/" + g, "https://www.dealabs.com", None)
            for g in ("informatique", "ecouteurs", "tablettes", "appareils-photo", "apple", "trottinettes-electriques")]


def pages_du_tour() -> list:
    k = int(time.time() // 600) % len(ROTATION)
    return PAGES + [ROTATION[k], ROTATION[(k + 1) % len(ROTATION)]]

# Produits spéculatifs : souvent revendus AU-DESSUS du prix neuf (sources dans le rapport).
# Alerte dès qu'ils sont disponibles chez un marchand fiable, même sans grosse remise.
SPECULATIFS = [
    ("Pokémon scellé", r"pokemon", r"\b(etb|coffret|display|booster|bundle|tripack|blister|"
     r"elite trainer|dresseur d.elite|collection premium|mini.tin|pokebox)", 300, 0,
     "Le scellé Pokémon se revend souvent bien au-dessus du prix neuf (30 ans de la licence). "
     "Garde-le scellé."),
    ("One Piece scellé", r"one piece", r"\b(display|booster|carte|tcg|card game|starter deck)", 250, 0,
     "Les boosters One Piece TCG partent souvent au-dessus du prix neuf."),
    ("LEGO à prix cassé", r"\blego\b", r"\b(icons|ideas|ucs|ultimate collector|technic|star wars|"
     r"harry potter|botanicals|art)\b", 300, 0.30,
     "LEGO de collection à −30 % ou plus : revendable vite, ou à garder scellé "
     "(+22 % en médiane un an après le retrait d'un set)."),
]
# Produits de collection : leur prix d'occasion peut dépasser le prix neuf (pas de plafond)
COLLECTION = r"\b(lego|pokemon|one piece|jordan|dunk|yeezy|samba|moncler|stone island|arcteryx|carhartt|ralph lauren|the north face|canada goose)\b"
EXCLU_SPECULATIF = r"\b(jeu|switch|ps5|xbox|t-shirt|peluche|coloriage|pyjama|sweat|mug|figurine|chaussettes|livre)\b"

# Règles (modifiables) ---------------------------------------------------------
PRIX_MIN, PRIX_MAX = 15, 500          # budget par article
MARGE_MIN_EUR, MARGE_MIN_PCT = 15, 0.25          # choix de l utilisateur (26/12) : 15 € et 25 %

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
MARCHANDS_EN_PLUS = {"intersport", "uniqlo", "lacoste", "smyths", "euronics", "go sport", "sephora",
                     "nocibe", "jd sports", "courir", "snipes", "asos", "galeries lafayette", "printemps",
                     "sarenza", "pixmania", "top achat",
"decathlon", "ikea", "lidl", "apple", "nike", "adidas", "foot locker",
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

def speculatif(t: dict, tn: str) -> tuple | None:
    if re.search(EXCLU_SPECULATIF, tn):
        return None
    prix, ref = t.get("price") or 0, t.get("nextBestPrice") or 0
    remise = 1 - prix / ref if ref > prix > 0 else 0
    if re.search(r"precommande|pre-commande", tn):
        return None
    for nom, marque, produit, prix_max, min_remise, note in SPECULATIFS:
        if re.search(marque, tn) and re.search(produit, tn) and prix <= prix_max and remise >= min_remise:
            return nom, note
    return None

def evaluer(t: dict, site: str = "https://www.dealabs.com", hotes: tuple | None = None) -> dict | None:
    """Renvoie l'opportunité chiffrée, ou None si le deal ne vaut pas une alerte."""
    if t.get("type") != "Deal" or t.get("isExpired") or t.get("isGone"):
        return None
    prix, ref = t.get("price"), t.get("nextBestPrice")
    groupe = (t.get("mainGroup") or {}).get("threadGroupUrlName", "")
    titre = t.get("title", "")
    tn = base.norm(titre)
    if t.get("isLocal") and not re.search(r"\((75|77|78|91|92|93|94|95)\)|paris|ile-de-france|idf", tn):
        return None                               # offre en magasin loin de Paris
    spec = speculatif(t, tn) if prix and prix >= 5 and fiable(t) and not re.search(
        r"\b(occasion|reconditionn|vendeur tiers|dematerialise)", tn) else None
    if spec:
        return {
            "id": ("md-" if "mydealz" in site else "") + str(t["threadId"]), "titre": titre,
            "prix": prix, "ref": ref or prix, "port": 0, "revente": 0, "marge": 0, "roi": 0,
            "remise": (1 - prix / ref) if ref and ref > prix else 0, "temp": t.get("temperature") or 0,
            "marchand": (t.get("merchant") or {}).get("merchantName") or t.get("linkHost") or "",
            "local": bool(t.get("isLocal")), "groupe": groupe, "spec": spec,
            "url": f"{site}/{'bons-plans' if 'dealabs' in site else 'deals'}/{t.get('titleSlug', 'deal')}-{t['threadId']}",
            "site": "mydealz 🇩🇪" if "mydealz" in site else "Dealabs",
        }
    if not prix or not ref or not (PRIX_MIN <= prix <= PRIX_MAX) or ref <= prix:
        return None
    hote = (t.get("linkHost") or "").lower()
    if hotes and not any(hote == h or hote.endswith("." + h) for h in hotes):
        return None
    if groupe in GROUPES_EXCLUS or any(h in hote for h in HOTES_DEMAT):
        return None
    # \b : « table » ne doit pas exclure « portable »
    vet = comp.modele_vetement(comp.norm(titre)) and comp.prix_vinted(titre, neuf=True)
    exclus = [m for m in MOTS_EXCLUS if not (vet and m in ("tailles", "taille "))]   # vêtement coté : la taille n'exclut plus
    if any(re.search(r"\b" + re.escape(base.norm(m)), tn) for m in exclus) or not fiable(t):
        return None
    # Seule référence acceptée : le prix auquel CE produit se revend vraiment sur Vinted.
    # Sans cote Vinted fiable, pas d'alerte (les estimations « prix neuf × coefficient »
    # faisaient passer des produits qu'on trouve encore moins cher sur Vinted).
    vt = comp.prix_vinted(titre, neuf=True)
    if not vt:
        return remise_extreme(t, titre, tn, prix, ref, groupe, hote, site)
    port = 0 if (t.get("shipping") or {}).get("isFree") else float((t.get("shipping") or {}).get("price") or 0)
    cout = prix + port
    if cout > vt["p10"] or cout < 0.3 * vt["ref"]:   # sous 30 % : sûrement un accessoire, pas le produit
        return None                              # Vinted en a déjà de moins chers : rien à gagner
    revente = vt["ref"]
    if not re.search(COLLECTION, tn):
        # Sur Vinted, les vendeurs affichent souvent plus que le prix neuf sans vendre :
        # au-delà de 85 % du prix neuf, un acheteur prend du neuf.
        revente = min(revente, 0.85 * ref)
    source = (f"un des moins chers parmi {vt['n']} annonces Vinted « {vt['modele']} » "
              + ("neuves" if vt["neuf"] else "en très bon état"))
    marge = revente - cout
    if marge < MARGE_MIN_EUR or marge / cout < MARGE_MIN_PCT:
        return None
    return {
        "id": ("md-" if "mydealz" in site else "") + str(t["threadId"]), "titre": titre, "prix": prix, "ref": ref, "port": port,
        "revente": revente, "marge": marge, "roi": marge / (prix + port), "vt": vt,
        "remise": 1 - prix / ref, "temp": t.get("temperature") or 0, "source": source,
        "marchand": (t.get("merchant") or {}).get("merchantName") or hote,
        "local": bool(t.get("isLocal")), "groupe": groupe,
        "url": f"{site}/{'bons-plans' if 'dealabs' in site else 'deals'}/{t.get('titleSlug', 'deal')}-{t['threadId']}",
        "site": "mydealz 🇩🇪" if "mydealz" in site else "Dealabs",
    }

# Remises extrêmes (souvent des erreurs de prix) : sans cote Vinted, on estime prudemment
# la revente avec la part du prix habituel qu'un acheteur d'occasion paie pour du neuf.
REMISE_EXTREME, TEMP_EXTREME = 0.55, 30


def remise_extreme(t, titre, tn, prix, ref, groupe, hote, site) -> dict | None:
    remise = 1 - prix / ref
    if remise < REMISE_EXTREME or (t.get("temperature") or 0) < TEMP_EXTREME:
        return None
    if re.search(r"\b(via|odr|remboursement|coupon|code|carte|fidelite|cagnotte|reprise|lot de|pack de)\b", tn):
        return None                       # la remise n'est pas un vrai prix en caisse
    if re.search(r"\b(echo|fire tv|kindle|ring|blink|alexa|google nest|chromecast)\b", tn):
        return None                       # appareils bradés en permanence : revente faible
    coef = COEF.get(groupe, COEF_DEFAUT)
    for marque, c in BONUS_MARQUES.items():
        if marque in tn:
            coef = max(coef, c)
    port = 0 if (t.get("shipping") or {}).get("isFree") else float((t.get("shipping") or {}).get("price") or 0)
    cout = prix + port
    revente = coef * ref * 0.9            # 10 % de marge de sécurité en plus
    marge = revente - cout
    if marge < MARGE_MIN_EUR or marge / cout < MARGE_MIN_PCT:
        return None
    return {
        "id": ("md-" if "mydealz" in site else "") + str(t["threadId"]), "titre": titre, "prix": prix, "ref": ref,
        "port": port, "revente": revente, "marge": marge, "roi": marge / cout, "vt": None, "estime": True,
        "remise": remise, "temp": t.get("temperature") or 0,
        "source": f"estimation : ~{coef * 90:.0f} % du prix habituel, sans cote Vinted pour ce modèle",
        "marchand": (t.get("merchant") or {}).get("merchantName") or hote,
        "local": bool(t.get("isLocal")), "groupe": groupe,
        "url": f"{site}/{'bons-plans' if 'dealabs' in site else 'deals'}/{t.get('titleSlug', 'deal')}-{t['threadId']}",
        "site": "mydealz 🇩🇪" if "mydealz" in site else "Dealabs",
    }


_REVENTES = None
_SIGS = None


def revente_reelle(titre: str) -> tuple[float, str, bool] | None:
    """Prix de revente observé pour CE modèle et CETTE version : d'abord les annonces Leboncoin
    apprises par l'agent (même modèle, même stockage, au moins 5), sinon l'étude de marché."""
    global _REVENTES, _SIGS
    mod = comp.modele(titre)
    if not mod:
        return None
    vt = comp.prix_vinted(titre, neuf=True)      # 1) Vinted : prix auquel le produit neuf se revend vraiment
    if vt:
        return vt["ref"], (f"un des moins chers parmi {vt['n']} annonces Vinted « {mod} » "
                           + ("neuves" if vt["neuf"] else "en très bon état")), True
    sig = comp.signature(titre)
    v = comp._parts(sig)["v"]
    try:
        if _SIGS is None:
            _SIGS = base.load_json(base.BASE / "leboncoin_stats.json", {}).get("sig") or {}
        hm = _SIGS.get(h("m:" + mod))
        neuf = comp.reference(sig.replace("n=0", "n=1"), hm) if hm else None
        ref = neuf or (comp.reference(sig.replace("n=1", "n=0"), hm) if hm else None)
        if ref:
            return ref["mediane"], f"médiane de {ref['n']} annonces Leboncoin « {mod} »" + (" neuves" if neuf else " d'occasion"), False
    except Exception as e:
        base.log(f"Arbitrage : historique Leboncoin illisible : {e!r}")
    if _REVENTES is None:
        _REVENTES = base.load_json(base.BASE / "reventes.json", {}).get("prix", {})
    # version exacte, sinon chaque variante seule (« slim,digital » -> « slim » ou « digital »), au plus bas
    essais = [v] + (v.split(",") if "," in v else []) + ([""] if not v else [])
    prix = [_REVENTES[k] for k in (h(f"m:{mod}|{x}") for x in essais) if k in _REVENTES]
    return (min(prix), f"étude de marché Leboncoin/Vinted « {mod} »", False) if prix else None


def recherche(titre: str) -> str:
    """Mots-clés courts pour vérifier les prix d'occasion (marque + modèle)."""
    t = re.sub(r"\[.*?\]|\(.*?\)", " ", titre)
    t = re.split(r" - | – |,", t)[0]
    return " ".join(t.split()[:6])

def message(o: dict) -> str:
    if o.get("spec"):
        nom, note = o["spec"]
        return "\n".join([
            f"🎯 {nom} disponible !",
            o["titre"][:110],
            f"🏷️ {o['prix']:.2f} € chez {o['marchand']}"
            + (f" (habituel {o['ref']:.0f} €)" if o["ref"] > o["prix"] else ""),
            f"📈 {note}",
            f"🔥 Popularité {o['site']} : {o['temp']:.0f}°" + (" · offre en magasin" if o["local"] else ""),
            "⚡ Ces produits partent en quelques minutes.",
        ])
    q = urllib.parse.quote(recherche(o["titre"]))
    alerte = "🚨 ERREUR DE PRIX probable ! " if o["remise"] >= 0.70 else ""
    lignes = [
        f"💰 {alerte}Revente possible : +{o['marge']:.0f} € estimés (+{o['roi'] * 100:.0f} %)",
        o["titre"][:110],
        f"🏷️ {o['prix']:.2f} € chez {o['marchand']}"
        + (f" + {o['port']:.2f} € de port" if o["port"] else "")
        + f" (habituel {o['ref']:.0f} €, −{o['remise'] * 100:.0f} %)",
        f"📈 Revente : ~{o['revente']:.0f} € ({o['source']})",
        (f"🟢 Moins cher que 90 % des annonces Vinted de ce modèle (les 10 % les moins chères partent dès {o['vt']['p10']:.0f} €)"
         if o.get("vt") else "⚠️ Revente estimée, pas mesurée : vérifie les prix Vinted (bouton) avant d'acheter"),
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
    nb_cartes = 0
    for url, site, hotes in pages_du_tour():
        try:
            cs = cards(base.fetch(url))
            nb_cartes += len(cs)
            for t in cs:
                o = evaluer(t, site, hotes)
                if o:
                    found[o["id"]] = o
        except Exception as e:
            base.log(f"Arbitrage : lecture {url} impossible : {e!r}")
        time.sleep(2)
    new = [o for o in found.values() if o["id"] not in seen]
    for o in sorted(new, key=lambda o: (not o.get("spec"), -o["marge"])):
        msg = message(o)
        if dry or not base.telegram_ok(cfg, "revente"):
            print(msg, "\n")
            continue
        try:
            base.send_telegram(cfg, msg, boutons(o), canal="revente")
            seen[o["id"]] = time.time()
            base.log(f"Arbitrage signalé : +{o['marge']:.0f} € · {o['titre'][:60]}")
            __import__("recap").noter("revente")
        except Exception as e:
            base.log(f"Arbitrage non envoyé : {e!r}")
    if not new:
        base.log(f"Arbitrage : rien de nouveau ({len(found)} opportunité(s) déjà signalée(s)).")
    if nb_cartes == 0:
        base.log("Arbitrage : aucune annonce lue (pages Dealabs changées ou bloquées ?)")
        if not dry:
            sys.exit(2)
    if not dry:
        cutoff = time.time() - 14 * 86400
        STATE.write_text(json.dumps({k: v for k, v in seen.items() if v > cutoff}, indent=1),
                         encoding="utf-8")

if __name__ == "__main__":
    main()
