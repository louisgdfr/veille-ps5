#!/usr/bin/env python3
"""
Agent Pépites (bot Telegram dédié, distinct du bot Revente) : propose des objets qui peuvent devenir viraux.

  Mode écoute (--ecoute SECONDES) : reste branché sur Telegram et répond à la seconde.
  ✅  → cherche seul les photos du produit (deal Dealabs, fiche AliExpress), monte un Reel avec voix off
        et sous-titres, le publie sur Instagram @pepites.drop (et TikTok si Zernio est connecté),
        puis t'envoie les liens, la vidéo et le lien d'achat AliExpress.
  ❌  → une autre pépite tout de suite (5 refus d'affilée = pause).
  « pépites » → le résultat de la recherche continue + une pépite. Le lot part aussi seul à 20 h.
  « prix 24,90 » → change le prix de la dernière pépite.

Usage : python3 pepites_agent.py [--ecoute 3600] [--dry-run] [--soumettre]
"""
import hashlib
import math
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.error
import urllib.request
import uuid
import queue
from datetime import datetime
from pathlib import Path

import ps5_watcher as base

CANDIDATS = base.BASE / "pepites_candidats.json"
ETAT = base.BASE / "pepites_etat.json"
HEURE_SOIR = 20          # le lot du jour part à 20 h
MAX_NON = 5              # après 5 « Non » d'affilée, on s'arrête jusqu'à la prochaine demande
AUTO_DELAI = 2 * 3600    # pas de réponse 2 h après la proposition du soir : la meilleure idée est publiée seule
DEMANDE = re.compile(r"^(/start|/pepites?|pepites?|pépites?|plus|encore|recherche|lot|envoie|go pepites?)\b")
DELAI_PHOTOS = 3 * 3600
HASHTAGS = {
    "deco": "#decochambre #roomdecor #pepite #trouvaille #tiktokmademebuyit",
    "tech": "#gadget #techtok #pepite #trouvaille #tiktokmademebuyit",
    "cuisine": "#cuisine #gadgetcuisine #pepite #trouvaille #tiktokmademebuyit",
    "beaute": "#beaute #skincare #pepite #trouvaille #tiktokmademebuyit",
    "": "#pepite #trouvaille #bonplan #tiktokmademebuyit #idéecadeau",
}


# Découverte continue : objets pas chers qui chauffent sur Dealabs (toutes les 2 h)
PAGES_DECOUVERTE = ["https://www.dealabs.com/groupe/decoration", "https://www.dealabs.com/groupe/luminaires",
                    "https://www.dealabs.com/groupe/maison-habitat", "https://www.dealabs.com/groupe/objets-connectes",
                    "https://www.dealabs.com/groupe/jeux-jouets", "https://www.dealabs.com/groupe/high-tech",
                    "https://www.dealabs.com/hot", "https://www.dealabs.com/nouveaux"]
PRIX_MAX_DECOUVERTE, TEMP_MIN_DECOUVERTE = 80, 60      # pas de vrai plafond : le score juge le potentiel
GADGET = re.compile(r"\b(lampe|veilleuse|projecteur|led|neon|book nook|puzzle 3d|maquette bois|peluche|mini|gadget|"
                    r"humidificateur|diffuseur|fidget|magnetique|aimant|levitation|lumineu\w*|galaxie|aurore|"
                    r"lave|cristal|sablier|horloge|reveil lumiere|enceinte|karaoke|polaroid|instantane|"
                    r"imprimante photo|thermique|jeu d.ambiance|jeu de soiree|anti.?stress|squishy|"
                    r"porte.?cles?|bijou de sac|terrarium|plante artificielle|bougie|tapis|coussin|"
                    r"insolite|original|rigolo|kawaii|capybara|chat|canard|couple|personnalis\w*)\b")
MARQUES = re.compile(r"\b(ikea|belkin|samsung|legrand|wahl|lego|pokemon|nintendo|sony|apple|xiaomi|philips|"
                     r"livarno|parkside|silvercrest|decathlon|kalenji|paladone|disney|marvel|mario|majorette|"
                     r"playmobil|hasbro|mattel|barbie|bosch|tefal|moulinex|seb|dyson|lidl)\b")
PAS_PEPITE = re.compile(r"\b(abonnement|forfait|carte|code|offert|gratuit|lot de \d+|pack de \d+|recharge|cartouche|"
                        r"cable|chargeur|adaptateur|pile|ampoule|lessive|couches|cafe|capsules|the |chocolat|biere|vin |"
                        r"livre|jeu video|ps[45]|xbox|switch|steam|film|dvd|blu.?ray|vetement|t ?shirt|chaussettes|"
                        r"outil|perceuse|vis|pneu|huile|creme|serum|shampo|parfum|medic|complement|bebe|"
                        r"enfant|siege|poussette|disque|ssd|cle usb|carte sd|memoire|ecran \d+|tv |television|"
                        r"smartphone|telephone|tablette|pc |ordinateur|forfait|assurance|voyage)\b")


def _image_dealabs(t: dict) -> str | None:
    im = t.get("mainImage") or {}
    if not (im.get("path") and im.get("name")):
        return None
    return f"https://static-pepper.dealabs.com/{im['path']}/{im['name']}/re/1024x1024/qt/80/{im.get('uid') or im['name'] + '.jpg'}"


def decouvrir(etat: dict):
    """Ajoute à etat["decouvertes"] les objets à moins de 80 € qui chauffent sur Dealabs."""
    if time.time() - etat.get("decouverte_t", 0) < 2 * 3600:
        return
    etat["decouverte_t"] = time.time()
    from arbitrage import cards
    connus = {d["q"] for d in etat.setdefault("decouvertes", [])}
    n = 0
    for url in PAGES_DECOUVERTE:
        try:
            page = base.fetch(url)
        except Exception as e:
            base.log(f"Pépites : {url} illisible : {e!r}")
            continue
        for t in cards(page):
            prix, temp = t.get("price") or 0, t.get("temperature") or 0
            titre = (t.get("title") or "").strip()
            tn = base.norm(titre)
            if (t.get("isExpired") or t.get("type") != "Deal" or not 3 <= prix <= PRIX_MAX_DECOUVERTE
                    or temp < TEMP_MIN_DECOUVERTE or PAS_PEPITE.search(tn) or re.match(r"\d", tn)
                    or not GADGET.search(tn) or MARQUES.search(tn) or re.search(r"selection|precommande", tn)):
                continue
            q = " ".join(re.sub(r"[^a-z0-9 ]", " ", tn).split()[:6])
            if q in connus or _id(q) in etat["produits"]:
                continue
            connus.add(q)
            n += 1
            etat["decouvertes"].append({
                "q": q, "nom": titre[:60], "categorie": url.rsplit("/", 1)[-1], "prix_achat": float(prix),
                "prix_revente": max(14.9, prix * 3), "score": round(min(8.0, 6.5 + temp / 500), 1),
                "pourquoi": f"{round(temp)}° sur Dealabs : les gens se l'arrachent à {prix:.2f} €.",
                "accroche": "Le gadget que tout le monde s'arrache", "atouts": [titre[:55]],
                "recherche_amazon": q, "image": _image_dealabs(t), "url": f"https://www.dealabs.com/bons-plans/{t.get('titleSlug', 'deal')}-{t.get('threadId')}",
                "t": time.time()})
        time.sleep(3)
    etat["decouvertes"] = [d for d in etat["decouvertes"] if time.time() - d["t"] < 10 * 86400][-300:]
    if n:
        base.log(f"Pépites : {n} objet(s) découvert(s) sur Dealabs.")


# Deuxième source : les gadgets qui se vendent par milliers sur AliExpress (demande prouvée),
# à petit prix, recherchés par thème (2 thèmes par passage, en rotation).
THEMES_ALI = ["gadget insolite", "lampe ambiance chambre", "veilleuse originale", "projecteur galaxie",
              "fidget anti stress", "gadget bureau", "decoration chambre led", "lampe lune 3d",
              "humidificateur flamme", "mini imprimante thermique", "gadget cuisine insolite",
              "porte cle original", "bijou de sac peluche", "enceinte lumineuse", "horloge led originale",
              "book nook", "lampe coucher soleil", "gadget voiture insolite", "cadeau couple original",
              "jouet magnetique adulte", "lampe nuage", "gadget salle de bain", "ventilateur portable mini",
              "lampe cristal tactile", "gadget animaux chat", "jeu de soiree adulte", "squishy geant"]
VENDUS_MIN_ALI, PRIX_MAX_ALI = 1000, 40
WAOUH = re.compile(r"\b(projecteur|projection|galaxie|aurore|levitation|cristal|sablier|lune|nuage|flamme|"
                   r"coucher de soleil|hologramme|3d|magnetique|fidget|squishy|book nook|terrarium|neon|"
                   r"lave|kawaii|capybara|insolite|rigolo|anti.?stress|bulles?|arc.?en.?ciel|etoiles?|"
                   r"astronaute|dinosaure|chat|mini imprimante|polaroid|karaoke|hypnoti\w*|zen)\b")
UTILITAIRE = re.compile(r"\b(bande|ruban|detecteur|capteur|meuleuse|perceuse|eplucheur|trancheur|rape|barre|"
                        r"placard|escalier|couloir|armoire|cuisine|outil|reparation|nettoyage|brosse|"
                        r"rangement|organisateur|support|crochet|adhesif|interrupteur|fournitures?|scolaires?|papeterie)\b")
MOTS_VIDES = re.compile(r"\b(nouveau|nouvelle|neuf|2024|2025|2026|pour|avec|de|du|des|la|le|les|en|et|a|au|aux|"
                        r"un|une|cadeau|cadeaux|haute|qualite|livraison|gratuite|hot|vente|top|best|forme|style|type|creatif|creative)\b")


def nom_ali(titre: str) -> str:
    """« Lampe de nuit LED 3D en forme de lune, veilleuse USB… » -> « lampe nuit led 3d lune »."""
    debut = re.split(r"[,|/(\[]", titre)[0].split()
    while debut and re.fullmatch(r"[A-Z0-9-]{2,}", debut[0]) and debut[0] not in ("LED", "USB", "RGB", "RVB", "3D", "DJ", "TV"):
        debut = debut[1:]                       # marque en capitales (« PZSUNLY ») : sans intérêt
    t = base.norm(" ".join(debut))
    t = MOTS_VIDES.sub(" ", re.sub(r"[^a-z0-9 ]", " ", t))
    mots = []
    for m in t.split():
        if m in ("directe", "direct", "impression", "usine", "gros", "vente", "chaude", "nouveau", "nouvelle", "nouveaute", "arrivee",
                 "livraison", "gratuite", "qualite", "haute", "original", "2024", "2025", "2026", "2027", "style", "double", "table"):
            continue                                # remplissage des titres AliExpress
        if re.fullmatch(r"\d+(w|v|ml|cm|mm|mah|pcs|pieces)?|[a-z]{1,3}\d{2,}[a-z]?", m):
            continue                                # référence ou mesure (« h01 », « 20w ») : imprononçable
        if m not in mots and m not in ("gadget", "gadgets", "d", "l", "s", "anti") or (m == "anti" and "anti" not in mots):
            mots.append(m)
    return " ".join(mots[:5])


def _proche(q: str, connus: set) -> bool:
    banals = {"led", "lampe", "veilleuse", "mini", "usb", "lumiere", "nuit", "chambre", "rechargeable"}
    m = set(q.split()) - banals
    return not m or any(m <= set(k.split()) or len(m & (set(k.split()) - banals)) >= max(2, 0.6 * len(m))
                        for k in connus)


def decouvrir_ali(etat: dict, n_themes: int = 2):
    import aliexpress
    i = etat.get("theme_ali", 0)
    connus = {d["q"] for d in etat.setdefault("decouvertes", [])} | {c["q"] for c in base.load_json(CANDIDATS, [])}
    n = 0
    for k in range(n_themes):
        theme = THEMES_ALI[(i + k) % len(THEMES_ALI)]
        try:
            res = aliexpress.chercher(theme)
        except Exception as e:
            base.log(f"Pépites : AliExpress « {theme} » illisible : {e!r}")
            break
        if not res:
            break                                       # limite de requêtes : on reprendra plus tard
        pris = 0
        for r in sorted(res, key=lambda r: -r["vendus"])[:15]:
            tn = base.norm(r["titre"])
            if (pris >= 2 or r["vendus"] < VENDUS_MIN_ALI or not 1.5 <= r["prix"] <= PRIX_MAX_ALI
                    or aliexpress.EXCLUS.search(tn) or PAS_PEPITE.search(tn) or MARQUES.search(tn)
                    or UTILITAIRE.search(tn) or not WAOUH.search(tn)):
                continue
            q = nom_ali(r["titre"])
            if len(q.split()) < 2 or _proche(q, connus) or _id(q) in etat["produits"]:
                continue
            connus.add(q)
            n += 1
            pris += 1
            etat["decouvertes"].append({
                "q": q, "nom": q.capitalize(), "categorie": theme, "prix_achat": r["prix"],
                "prix_revente": max(14.9, r["prix"] * 3.2), "score": round(6.0 + math.log10(r["vendus"]) * 0.25, 1),
                "pourquoi": f"{r['vendus']:,} ventes sur AliExpress à {r['prix']:.2f} € : la demande est prouvée, "
                            "et peu de gens le connaissent en France.".replace(",", " "),
                "accroche": "Le gadget que personne ne connaît encore", "atouts": [],
                "recherche_amazon": q, "image": r["image"], "ali_url": r["url"], "t": time.time()})
            etat.setdefault("ali", {})[_id(q)] = {"prix": r["prix"], "vendus": r["vendus"], "url": r["url"],
                                                   "t": time.time()}
        time.sleep(8)
    etat["theme_ali"] = (i + n_themes) % len(THEMES_ALI)
    if n:
        base.log(f"Pépites : {n} gadget(s) très vendu(s) repéré(s) sur AliExpress.")


def _id(q: str) -> str:
    return hashlib.sha256(q.encode()).hexdigest()[:8]


def prix_psycho(x: float) -> str:
    """24.3 -> « 24,90 € » ; 9 -> « 9,90 € »."""
    p = max(4.9, round(x) - 0.1)
    return f"{p:.2f} €".replace(".", ",")


def _bot(cfg):
    """Bot Pépites dédié (gadgets et Reels). Rien ne part tant qu'il n'est pas configuré."""
    rv = cfg.get("telegram_pepites") or {}
    return rv.get("token"), str(rv.get("chat_id", ""))


def envoyer(cfg, texte: str, boutons: list | None = None, dry=False) -> int | None:
    """Envoie un message ; renvoie son identifiant (pour le modifier ensuite)."""
    if dry:
        print(texte, boutons or "")
        return None
    token, chat = _bot(cfg)
    data = {"chat_id": chat, "text": texte, "disable_web_page_preview": "true"}
    if boutons:
        data["reply_markup"] = json.dumps({"inline_keyboard": boutons})
    return base._telegram(token, "sendMessage", data).get("result", {}).get("message_id")


def editer(cfg, message_id, texte: str | None = None, boutons: list | None = None, dry=False):
    """Modifie un message déjà envoyé (texte et/ou boutons) : la conversation reste propre."""
    if dry or not message_id:
        if dry and texte:
            print("(modifié)", texte)
        return
    token, chat = _bot(cfg)
    data = {"chat_id": chat, "message_id": message_id}
    if boutons is not None:
        data["reply_markup"] = json.dumps({"inline_keyboard": boutons})
    try:
        if texte is None:
            base._telegram(token, "editMessageReplyMarkup", data)
        else:
            base._telegram(token, "editMessageText", {**data, "text": texte, "disable_web_page_preview": "true"})
    except Exception as e:
        if "not modified" not in str(e):
            base.log(f"Pépites : modification du message impossible : {e!r}")


def envoyer_video(cfg, chemin: str, legende: str, boutons: list | None = None):
    token, chat = _bot(cfg)
    limite = "----" + uuid.uuid4().hex
    corps = bytearray()
    champs = [("chat_id", chat), ("caption", legende[:1000]), ("supports_streaming", "true")]
    if boutons:
        champs.append(("reply_markup", json.dumps({"inline_keyboard": boutons})))
    for k, v in champs:
        corps += f"--{limite}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    corps += (f"--{limite}\r\nContent-Disposition: form-data; name=\"video\"; filename=\"reel.mp4\"\r\n"
              f"Content-Type: video/mp4\r\n\r\n").encode() + Path(chemin).read_bytes() + f"\r\n--{limite}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendVideo", data=bytes(corps),
                                 headers={"Content-Type": f"multipart/form-data; boundary={limite}"})
    for essai in range(3):                     # l'envoi de 15-20 Mo expire parfois : on recommence
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                json.loads(r.read())
            return
        except urllib.error.HTTPError:
            raise                              # refus de Telegram : réessayer ne changerait rien
        except OSError as e:
            if essai == 2:
                raise
            base.log(f"Pépites : envoi vidéo interrompu, nouvel essai : {e!r}")
            time.sleep(5)


def telecharger_photo(cfg, file_id: str, dossier: Path) -> str | None:
    token, _ = _bot(cfg)
    try:
        chemin = base._telegram(token, "getFile", {"file_id": file_id})["result"]["file_path"]
        dest = dossier / (file_id[-12:] + (Path(chemin).suffix or ".jpg"))
        with urllib.request.urlopen(f"https://api.telegram.org/file/bot{token}/{chemin}", timeout=60) as r:
            dest.write_bytes(r.read())
        return str(dest)
    except Exception as e:
        base.log(f"Pépites : photo illisible : {e!r}")
        return None


SANS_FILM = ("🎞️ Plus de film prêt. Je préfère ne rien publier plutôt qu'un film moyen. L'atelier en cherche de nouveaux ; "
             "tu peux aussi me dire un objet : « fais un film sur une lampe méduse ».")


def soumettre(cfg, etat, cands, dry, voulu=None):
    """Propose le prochain film prêt, ou celui demandé (voulu), dont le prix et la légende déjà choisis sont gardés."""
    deja = {} if voulu else etat["produits"]
    for c in films():                          # seulement des produits filmés : plus de diaporama de photos
        pid = _id(c["q"])
        if pid in deja or (voulu and pid != voulu):
            continue
        ancien = etat["produits"].get(pid, {})
        prix = prix_psycho(float(c.get("prix_revente") or (c.get("prix_achat") or 10) * 3))
        ali = etat.get("ali", {}).get(pid) or {}
        if c.get("film"):
            ali = {"prix": c["prix_achat"], "vendus": c["vendus"], "url": c["ali_url"], "titre": c["nom"]}
            etat.setdefault("ali", {})[pid] = {**ali, "t": time.time()}
        elif ali.get("prix"):
            prix = _cible_prix(ali["prix"], prix)
        etat["produits"][pid] = {"q": c["q"], "statut": "attente", "prix": ancien.get("prix") or prix, "photos": [], "t": time.time(),
                                 "c": c, **{k: ancien[k] for k in ("legende", "sans_auto") if k in ancien}}
        prix = etat["produits"][pid]["prix"]
        achat = ali.get("prix") or c.get("prix_achat")
        amazon = "https://www.amazon.fr/s?k=" + urllib.parse.quote_plus(c.get("recherche_amazon") or c["q"])
        texte = "\n".join(x for x in [
            f"💎 Pépite" + (f" (essai {etat.get('serie_non', 0) + 1}/{MAX_NON})" if etat.get("serie_non") else "")
            + (" · 🆕 repérée aujourd'hui" if c.get("url") else ""),
            f"{c.get('nom') or c['q'].capitalize()}",
            f"🛒 Achat ~{achat:.0f} € · prix conseillé {prix}" + (f" (×{float(prix.split()[0].replace(',', '.')) / achat:.1f})" if achat else ""),
            f"🔥 Pourquoi : {c.get('pourquoi', '')}",
            f"🎬 Idée de Reel : {c.get('idee_reel', '')}" if c.get("idee_reel") else "",
            (lambda a: f"📦 Vérifié sur AliExpress : {a['vendus']:,} vendus".replace(",", " ") if a and a.get("prix")
             else "")(etat.get("ali", {}).get(pid)),
            f"⭐ Potentiel : {score_reel(c, etat.get('ali', {}).get(pid)):.1f}/10",
            "🎞️ Film déjà prêt. ✅ = je le publie · ❌ = une autre",
        ] if x)
        if not dry:
            __import__("recap").noter("pepites_prop")
        etat["produits"][pid]["msg"] = envoyer(cfg, texte, [[{"text": "✅ Oui", "callback_data": f"pp:oui:{pid}"},
                              {"text": "❌ Non", "callback_data": f"pp:non:{pid}"}],
                             [{"text": "🛒 Amazon", "url": amazon},
                              {"text": "🔎 Google Shopping", "url": "https://www.google.com/search?tbm=shop&q="
                               + urllib.parse.quote_plus(c.get("recherche_amazon") or c["q"])}]] +
                     ([[{"text": "🔥 Le deal Dealabs", "url": c["url"]}]] if c.get("url") else []), dry)
        return pid
    return None


def envoyer_lot(cfg, etat, cands, dry):
    """Le résultat des recherches depuis la dernière fois, puis UNE pépite (chaque « Non » en amène une autre)."""
    depuis = etat.get("dernier_lot", 0)
    neuves = [d for d in etat.get("decouvertes", []) if d.get("t", 0) > depuis]
    restantes = sum(1 for c in films() if _id(c["q"]) not in etat["produits"])
    if not restantes:
        envoyer(cfg, SANS_FILM, dry=dry)
        etat["dernier_lot"] = time.time()
        return
    envoyer(cfg, f"🔎 Recherche continue — {datetime.now():%d/%m %H:%M}\n"
                 f"• {len(neuves)} gadget(s) repéré(s) sur Dealabs depuis la dernière fois\n"
                 f"• {restantes} film(s) prêt(s) à publier\n"
                 f"Voici la meilleure. ❌ = je t'en propose une autre (jusqu'à {MAX_NON}).", dry=dry)
    etat["serie_non"] = 0
    pid = soumettre(cfg, etat, cands, dry)
    etat["dernier_lot"] = time.time()
    if pid:
        base.log(f"Pépites : « {etat['produits'][pid]['q']} » soumis.")


def _cible_prix(achat: float | None, prix: str) -> str:
    """Le prix affiché reste nettement au-dessus du prix d'achat (port compris)."""
    if not achat:
        return prix
    v = float(prix.split()[0].replace(",", "."))
    return prix if v >= achat * 1.6 + 3 else prix_psycho(achat * 1.6 + 3)


def trouver_photos(c: dict, dossier: Path, file_ids: list, cfg) -> tuple[list[str], dict | None]:
    """Photos du produit, sans rien te demander : les tiennes si tu en as envoyé, sinon l'image du deal
    Dealabs et les photos de la fiche AliExpress la plus proche (vrai prix d'achat au passage)."""
    photos = [x for x in (telecharger_photo(cfg, f, dossier) for f in file_ids[:4]) if x]
    urls, ali = [], None
    if c.get("image"):
        urls.append(c["image"])
    try:
        import aliexpress
        attendu = c.get("prix_achat")
        m = re.search(r"/item/(\d+)\.html", c.get("ali_url") or "")
        if m:                                   # repéré directement sur AliExpress : la fiche exacte
            try:
                imgs = aliexpress.images_fiche(m.group(1)) or []
            except Exception:
                imgs = []
            ali = {"titre": c.get("nom") or c["q"], "prix": attendu, "url": c["ali_url"], "vendus": 0,
                   "images": imgs[:6]} if imgs else None
        ali = ali or aliexpress.trouver(c["q"], prix_attendu=attendu) or (
            aliexpress.trouver(c["recherche_amazon"], prix_attendu=attendu) if c.get("recherche_amazon") else None)
        if ali:
            urls += ali["images"]
        if not urls and m:                      # fiche sans photos : au moins la vignette de CE produit dans la recherche
            urls += [x["image"] for x in aliexpress.chercher(c["q"]) if x["id"] == m.group(1)][:1]
    except Exception as e:
        base.log(f"Pépites : AliExpress illisible : {e!r}")
    for k, u in enumerate(urls[:6]):
        dest = dossier / f"web{k}.jpg"
        for essai in range(3):                 # le CDN d'images coupe parfois : on réessaie, puis via curl
            try:
                if essai < 2:
                    req = urllib.request.Request(u, headers={"User-Agent": base.UA, "Referer": "https://fr.aliexpress.com/"})
                    with urllib.request.urlopen(req, timeout=25) as r:
                        dest.write_bytes(r.read())
                else:
                    subprocess.run(["curl", "-sL", "-m", "40", "-A", base.UA, "-o", str(dest), u], check=True)
                if dest.exists() and dest.stat().st_size > 5000:
                    photos.append(str(dest))
                    break
            except Exception as e:
                if essai == 2:
                    base.log(f"Pépites : photo illisible ({u[:60]}) : {e!r}")
                time.sleep(2)
    return photos, ali


def heberger(video: str, p: dict) -> str:
    """Met la vidéo en ligne (release GitHub publique « reels ») : Instagram et TikTok viennent la chercher."""
    nom = f"{_id(p['q'])}-{int(time.time())}.mp4"
    depot = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                           capture_output=True, text=True, check=True, cwd=base.BASE).stdout.strip()
    if subprocess.run(["gh", "release", "view", "reels"], capture_output=True, cwd=base.BASE).returncode:
        subprocess.run(["gh", "release", "create", "reels", "--title", "Reels publiés",
                        "--notes", "Vidéos publiées sur @pepites.drop"], check=True, cwd=base.BASE)
    dest = Path(video).with_name(nom)
    shutil.copy(video, dest)
    subprocess.run(["gh", "release", "upload", "reels", str(dest), "--clobber"], check=True, cwd=base.BASE)
    return f"https://github.com/{depot}/releases/download/reels/{nom}"


VIDEOS = base.BASE / "videos_produits.json"


def trouver_videos(c: dict, p: dict, dossier: Path, cfg) -> list[str]:
    """Vraies vidéos du produit : celles que tu as envoyées sur Telegram, puis la bibliothèque
    (vidéos des fiches AliExpress, relevées dans Chrome). Le Reel est monté dessus en priorité."""
    out = [x for x in (telecharger_photo(cfg, f, dossier) for f in (p.get("videos") or [])[-3:]) if x]
    try:
        biblio = json.loads(Path(VIDEOS).read_text())
    except Exception:
        biblio = {}
    m = re.search(r"/item/(\d+)\.html", (p.get("ali") or {}).get("url") or c.get("ali_url") or "")
    urls = list(biblio.get(_id(c["q"]), {}).get("videos", []))
    if m:
        urls += [u for e in biblio.values() if m.group(1) in e.get("pids", []) for u in e.get("videos", [])]
    for k, u in enumerate(dict.fromkeys(urls)):
        if len(out) >= 3:
            break
        dest = dossier / f"vid{k}.mp4"
        try:
            subprocess.run(["curl", "-sL", "-m", "90", "-A", base.UA, "-o", str(dest), u], check=True)
            if dest.stat().st_size > 100_000:
                out.append(str(dest))
        except Exception as e:
            base.log(f"Pépites : vidéo illisible ({u[:60]}) : {e!r}")
    return out


def fabriquer_reel(cfg, etat, pid: str, dry: bool, apercu: bool = False):
    """Tout le parcours d'un ✅, avec un message d'avancement mis à jour en direct."""
    import reel
    with VERROU:
        p = etat["produits"][pid]
        c = p["c"]
    nom = c.get("nom") or c["q"].capitalize()
    suivi = p.get("msg_suivi") or envoyer(cfg, f"🎬 « {nom} » : je cherche les photos du produit…", dry=dry)
    etapes = []

    def etape(t):
        etapes.append(t)
        editer(cfg, suivi, f"🎬 « {nom} »\n" + "\n".join(etapes), dry=dry)

    film = FILMS / c["film"] if c.get("film") and not p.get("videos") else None
    with tempfile.TemporaryDirectory() as d:
        if film:
            photos, ali = [], {"titre": nom, "prix": c["prix_achat"], "url": c["ali_url"], "vendus": c["vendus"]}
        else:
            photos, ali = trouver_photos(c, Path(d), p.get("photos", []), cfg) if not dry else ([], None)
        videos = [str(film)] if film else trouver_videos(c, p, Path(d), cfg) if not dry else []
        if videos:
            etape(f"🎞️ {len(videos)} vraie(s) vidéo(s) du produit : le Reel est monté dessus")
        if not photos and not videos and not dry:
            with VERROU:
                p.update(statut="photos", msg_suivi=suivi)
                sauver(etat)
            editer(cfg, suivi, f"🎬 « {nom} »\n📸 Je n'ai trouvé aucune photo fiable de ce produit. Envoie-moi "
                               f"une capture d'écran et je lance le Reel aussitôt.")
            return
        with VERROU:
            if ali:
                p["ali"] = {k: ali[k] for k in ("titre", "prix", "url", "vendus")}
                p["prix"] = p["prix"] if film else _cible_prix(ali["prix"], p["prix"])
            prix = p["prix"]
        sortie = str(Path(d) / "reel.mp4")
        accroche = c.get("accroche") or ""
        if film:
            etape("🎞️ Film déjà monté")
            shutil.copy(film, sortie)
            Path(sortie + ".ia").touch()           # voix de synthèse : signalée à TikTok
        else:
            etape(f"✅ {len(photos)} photo(s) trouvée(s)" + (f" · achat AliExpress {ali['prix']:.2f} €" if ali else ""))
            etape("⏳ Montage : détourage du produit, voix, musique, effets ("
                  + ("6-8 min avec ta voix" if etat.get("voix") == "clone" else "2-4 min") + ")…")
            atouts = [a for a in (c.get("atouts") or []) if a and a.lower()[:25] not in nom.lower()]
            if c.get("url") and not c.get("idee_reel") and not c.get("textes_ok"):   # découverte Dealabs : pas d'atout rédigé
                atouts = []
            if len(atouts) < 2:                                   # atouts tirés de la fiche produit
                atouts += reel.atouts_du_titre(" ".join([c.get("nom") or "", (ali or {}).get("titre") or ""]))
            ambiances = []
            if not videos and not dry:
                import ambiance
                ambiances = ambiance.telecharger(nom)
            mode_voix = etat.get("voix") or "naturelle"
            reel.fabriquer(sortie, nom, accroche, atouts, prix, photos, voix=mode_voix,
                           hauteur=etat.get("voix_hauteur", -1.5) if mode_voix == "clone" else 0.0,
                           videos=videos, ambiances=ambiances, genre=etat.get("voix_genre", "homme"))
        etapes[-1] = "✅ Vidéo montée"
        cat = next((k for k in HASHTAGS if k and k in (c.get("categorie") or "")), "")
        legende = ((f"{reel.accents(accroche)} 👀\n" if accroche else "") + f"{reel.accents(nom)} — {prix}\n"
                   f"💬 Commente « {c.get('mot') or reel.mot_cle(nom)} » et je t'envoie le lien · envoi partout en France\n"
                   + ("Voix générée par IA · images du fabricant\n" if film else "") +
                   f"{HASHTAGS[cat]}")
        if p.get("legende"):
            legende = "\n".join([p["legende"], *legende.split("\n")[1 if not accroche else 2:]])
        if apercu and not dry:                 # remplacement : d'abord un aperçu, publication sur ton feu vert
            envoyer_video(cfg, sortie, f"🎬 Nouvelle version de « {nom} » (pas publiée).\nSi elle te plaît : supprime "
                                       f"l'ancienne dans Instagram/TikTok, puis appuie ici 👇",
                          [[{"text": "✅ Publier cette version", "callback_data": f"pp:pub:{pid}"}]])
            with VERROU:
                p["statut"] = "reel" if p.get("liens") else "attente"
                sauver(etat)
            editer(cfg, suivi, f"🎬 « {nom} »\n" + "\n".join(etapes))
            return
        if dry:
            print("Reel :", sortie, "\n", legende)
            return
        liens = dict(p.get("liens") or {})         # déjà en ligne quelque part (passage interrompu) : on ne republie pas
        try:
            etape("⏳ Mise en ligne…")
            url = heberger(sortie, p)
            etapes.pop()
        except Exception as e:
            url = None
            etapes[-1] = "⚠️ Mise en ligne impossible"
            base.log(f"Pépites : hébergement impossible : {e!r}")
        import instagram
        import tiktok
        if url and "Instagram" not in liens and all(instagram.config()):
            etape("⏳ Publication Instagram…")
            try:
                liens["Instagram"] = instagram.publier_reel(url, legende) or "https://www.instagram.com/pepites.drop/"
                _noter_liens(etat, p, liens)
                etapes[-1] = "✅ Publié sur Instagram"
            except Exception as e:
                etapes[-1] = "⚠️ Instagram a refusé (détail dans le journal)"
                base.log(f"Pépites : Instagram impossible : {e!r}")
                p["erreur_ig"] = str(e)[:200]
        if "TikTok" not in liens and tiktok.actif():
            etape("⏳ Publication TikTok…")
            try:
                liens["TikTok"] = tiktok.publier(sortie, legende, ia=Path(sortie + ".ia").exists())
                _noter_liens(etat, p, liens)
                etapes[-1] = "✅ Publié sur TikTok"
            except Exception as e:
                etapes[-1] = "⚠️ TikTok a refusé (détail dans le journal)"
                base.log(f"Pépites : TikTok impossible : {e!r}")
                p["erreur_tiktok"] = str(e)[:200]
        with VERROU:
            rate = not liens and (all(instagram.config()) or tiktok.actif())       # refusé partout : à refaire, pas « publié »
            p.update(statut="erreur" if rate else "reel", liens=liens, instagram=liens.get("Instagram"))
            __import__("recap").noter("pepites_reel")
            sauver(etat)
        boutons = [[{"text": f"👀 {k}", "url": v} for k, v in liens.items()]]
        if "TikTok" not in liens:
            boutons[0].append({"text": "📲 Publier sur TikTok", "url": "https://www.tiktok.com/upload"})
        if ali:
            boutons.append([{"text": f"🛒 Commander ({ali['prix']:.2f} € AliExpress)", "url": ali["url"]}])
        texte = ("✅ C'est en ligne : " + " + ".join(liens) if liens else "🎬 Ton Reel est prêt.") + \
                f"\n{nom} — {prix}" + (f"\n🛒 Achat {ali['prix']:.2f} € → marge ~{float(prix.split()[0].replace(',', '.')) - ali['prix']:.0f} €"
                                       if ali else "")
        envoyer_video(cfg, sortie, texte, [b for b in boutons if b])
        editer(cfg, suivi, f"🎬 « {nom} »\n" + "\n".join(etapes))
        if rate:
            envoyer(cfg, "⚠️ Rien n'est en ligne. Vérifie tes comptes, puis réessaie.",
                    [[{"text": "✅ Réessayer", "callback_data": f"pp:oui:{pid}"}]])
        if "TikTok" not in liens:
            envoyer(cfg, "📝 Légende pour TikTok :\n\n" + legende)
        base.log(f"Pépites : Reel « {p['q']} » terminé ({', '.join(liens) or 'non publié'}).")


VERROU = threading.RLock()
FILS: list = []


def sauver(etat):
    """Écriture atomique : la veille peut enregistrer le fichier à tout moment sans le trouver à moitié écrit."""
    with VERROU:
        tmp = ETAT.with_suffix(".tmp")
        tmp.write_text(json.dumps(etat, ensure_ascii=False, indent=0))
        os.replace(tmp, ETAT)


def _noter_liens(etat, p, liens):
    with VERROU:
        p["liens"] = dict(liens)
        sauver(etat)


def lancer_reel(cfg, etat, pid, dry, apercu=False):
    def travail():
        try:
            fabriquer_reel(cfg, etat, pid, dry, apercu=apercu)
        except Exception as e:
            base.log(f"Pépites : Reel impossible : {e!r}")
            with VERROU:
                en_ligne = bool(etat["produits"][pid].get("liens")) and not apercu
                etat["produits"][pid]["statut"] = "reel" if en_ligne else "erreur"
                sauver(etat)
            if en_ligne:
                return
            envoyer(cfg, f"⚠️ Le Reel a échoué ({str(e)[:150]}). Réappuie sur ✅ ou écris « pépites ».", dry=dry)
    t = threading.Thread(target=travail, daemon=False)
    t.start()
    FILS.append(t)


def score_reel(c: dict, ali: dict | None) -> float:
    """Potentiel corrigé par la réalité AliExpress : trouvable, vraiment acheté, avec une vraie marge."""
    s = float(c.get("score") or 0)
    if ali is None:
        return s
    if not ali.get("prix"):
        return s - 1.5                                  # introuvable : impossible à commander
    vendus, achat = ali.get("vendus") or 0, ali["prix"]
    s += min(1.2, math.log10(1 + vendus) * 0.3) - (0.6 if vendus < 50 else 0)
    revente = float(c.get("prix_revente") or achat * 3)
    ratio = max(revente, achat * 1.6 + 3) / achat
    s += 0.5 if ratio >= 4 else (-0.8 if ratio < 2.2 else 0)
    return round(s, 2)


def enrichir(etat: dict, n: int = 10):
    """Vérifie sur AliExpress les meilleures idées pas encore contrôlées (prix d'achat réel, nombre de ventes).
    Cache de 7 jours, n recherches par passage pour rester discret."""
    import aliexpress
    cache = etat.setdefault("ali", {})
    a_voir = [c for c in candidats(etat) if _id(c["q"]) not in etat["produits"]
              and time.time() - cache.get(_id(c["q"]), {}).get("t", 0) > 7 * 86400][:n]
    for c in a_voir:
        try:
            r = aliexpress.trouver(c["q"], prix_attendu=c.get("prix_achat"), images=False, strict=True) or (
                aliexpress.trouver(c["recherche_amazon"], prix_attendu=c.get("prix_achat"), images=False, strict=True)
                if c.get("recherche_amazon") and c["recherche_amazon"] != c["q"] else None)
        except Exception as e:
            base.log(f"Pépites : vérification AliExpress interrompue : {e!r}")
            break                                       # bloqué : on reprendra au prochain passage
        cache[_id(c["q"])] = ({"prix": r["prix"], "vendus": r.get("vendus") or 0, "url": r["url"], "t": time.time()}
                             if r else {"prix": None, "t": time.time()})
        time.sleep(8)
    for k in [k for k, v in cache.items() if time.time() - v.get("t", 0) > 30 * 86400]:
        del cache[k]                                    # cache limité à 30 jours
    vus = [c for c in a_voir if time.time() - cache.get(_id(c["q"]), {}).get("t", 0) < 3600]
    if vus:
        ok = sum(1 for c in vus if cache[_id(c["q"])].get("prix"))
        base.log(f"Pépites : {len(vus)} idée(s) vérifiée(s) sur AliExpress, {ok} trouvée(s).")


TEXTES = base.BASE / "pepites_textes.json"     # noms et accroches réécrits chaque jour par une tâche Claude


FILMS = base.BASE / "films"


def films() -> list:
    """Produits qui ont un vrai film prêt (atelier film_auto.py), dans l'ordre du catalogue."""
    return [{**c, "categorie": "deco", "score": 10, "textes_ok": True} for c in base.load_json(FILMS / "catalogue.json", [])
            if (FILMS / c["film"]).exists()]


def candidats(etat) -> list:
    cands = base.load_json(CANDIDATS, [])
    cache = etat.get("ali", {})
    textes = base.load_json(TEXTES, {})
    tous = [{**c, **{k: v for k, v in (textes.get(_id(c["q"])) or {}).items()
                     if k in ("nom", "accroche", "atouts", "pourquoi") and v},
             **({"textes_ok": True} if textes.get(_id(c["q"])) else {})}
            for c in etat.get("decouvertes", []) + cands]
    return sorted(tous, key=lambda c: -score_reel(c, cache.get(_id(c["q"]))))


def _retrouver(etat, pid):
    p = etat["produits"].get(pid)
    if p:
        return p
    c = next((c for c in candidats(etat) if _id(c["q"]) == pid), None)
    if c:
        p = etat["produits"][pid] = {"q": c["q"], "statut": "attente", "photos": [], "t": time.time(), "c": c,
                                     "prix": prix_psycho(float(c.get("prix_revente") or (c.get("prix_achat") or 10) * 3))}
    return p


def traiter_update(cfg, etat, u: dict, dry=False):
    """Un message ou un appui sur un bouton, traité aussitôt."""
    token, owner = _bot(cfg)
    if "callback_query" in u:
        cq = u["callback_query"]
        if str(cq.get("from", {}).get("id", "")) != owner:
            return
        data, msg = cq.get("data", ""), (cq.get("message") or {}).get("message_id")
        if not data.startswith("pp:") or data.count(":") != 2:
            try:
                base._telegram(token, "answerCallbackQuery", {"callback_query_id": cq["id"]})
            except Exception:
                pass
            return
        _, choix, pid = data.split(":")
        if choix == "sans":                      # pas de vidéo : montage avec les photos
            with VERROU:
                p = _retrouver(etat, pid)
                ok = bool(p) and p["statut"] == "video"
                if ok:
                    p["statut"] = "fabrication"
            try:
                base._telegram(token, "answerCallbackQuery", {"callback_query_id": cq["id"], "text": "⏳ C'est parti" if ok else "Déjà lancé"})
            except Exception:
                pass
            if ok:
                editer(cfg, msg, boutons=[[{"text": "📸 Montage avec les photos", "callback_data": "pp:x"}]], dry=dry)
                lancer_reel(cfg, etat, pid, dry)
            sauver(etat)
            return
        if choix == "pub":                       # remplacement validé après aperçu
            with VERROU:
                p = _retrouver(etat, pid)
                ok = bool(p) and p["statut"] != "fabrication" and not (p["c"].get("film") and p.get("liens") and not p.get("videos"))
                if ok:
                    p.update(statut="fabrication", t_oui=time.time())
                    p.pop("liens", None)             # nouvelle version voulue : elle part sur tous les comptes
                    p.pop("msg_suivi", None)
            try:
                base._telegram(token, "answerCallbackQuery", {"callback_query_id": cq["id"],
                                                              "text": "⏳ Je publie !" if ok else "Déjà en cours"})
            except Exception:
                pass
            if ok:
                editer(cfg, msg, boutons=[[{"text": "✅ Publication en cours", "callback_data": "pp:x"}]], dry=dry)
                lancer_reel(cfg, etat, pid, dry)
            sauver(etat)
            return
        with VERROU:
            p = _retrouver(etat, pid)
            # ✅ encore possible sur une pépite restée en attente de photo ou dont le Reel a échoué
            deja = not p or p["statut"] not in ("attente", "photos", "erreur")
            if not deja:
                if choix == "non":
                    p["statut"] = "non"
                    etat["serie_non"] = etat.get("serie_non", 0) + 1
                else:
                    etat["serie_non"] = 0
                    p.update(statut="fabrication", t_oui=time.time())
        reponse = ("Déjà traité" if deja else "⏳ Je lance le Reel !" if choix == "oui" else "OK, une autre arrive")
        try:
            base._telegram(token, "answerCallbackQuery", {"callback_query_id": cq["id"], "text": reponse})
        except Exception:
            pass
        if deja:
            return
        if choix == "non":
            editer(cfg, msg, boutons=[[{"text": "❌ Écartée", "callback_data": "pp:x"}]], dry=dry)
            if etat["serie_non"] < MAX_NON:
                with VERROU:
                    soumettre(cfg, etat, candidats(etat), dry)
            else:
                etat["serie_non"] = 0
                envoyer(cfg, f"❌ {MAX_NON} refus d'affilée : je fais une pause. Écris « pépites » pour reprendre.",
                        dry=dry)
        else:
            editer(cfg, msg, boutons=[[{"text": "✅ Validée — Reel en cours", "callback_data": "pp:x"}]], dry=dry)
            if not p.get("videos") and not a_une_video(p) and not cq.get("auto"):
                with VERROU:
                    p.update(statut="video", t_video=time.time())
                envoyer(cfg, f"🎞️ « {p['c'].get('nom') or p['q']} » validée ! Pour un Reel vraiment réaliste, envoie-moi une "
                             f"vidéo du produit (enregistrement d'écran de la vidéo de la fiche Amazon/AliExpress/TikTok). "
                             f"Sans vidéo d'ici 15 min, je monte avec les photos.",
                        [[{"text": "📸 Monter avec les photos", "callback_data": f"pp:sans:{pid}"}]], dry=dry)
                sauver(etat)
                return
            with VERROU:
                p["msg_suivi"] = envoyer(cfg, f"🎬 « {p['c'].get('nom') or p['q']} » validée à {p['prix']}. "
                                              f"Je cherche les photos, je monte et je publie (1 à 3 min)…", dry=dry)
            lancer_reel(cfg, etat, pid, dry)
        sauver(etat)
        return
    m = u.get("message") or {}
    if str(m.get("chat", {}).get("id", "")) != owner:
        return
    texte = (m.get("text") or m.get("caption") or "").strip()
    t = texte.lower()
    photo = (m.get("photo") or [{}])[-1].get("file_id")
    doc = m.get("document") or {}
    video = (m.get("video") or m.get("animation") or (doc if str(doc.get("mime_type", "")).startswith("video") else {})).get("file_id")
    vocal = (m.get("voice") or m.get("audio") or {}).get("file_id")
    if vocal:                                  # ton message vocal = la voix de tes prochains Reels
        enregistrer_voix(cfg, etat, vocal, (m.get("voice") or m.get("audio") or {}).get("duration", 0), dry)
        return
    if t in ("voix plus grave", "plus grave", "voix plus aigue", "voix plus aiguë", "plus aigu", "plus aiguë", "voix exacte"):
        h = etat.get("voix_hauteur", -1.5)
        h = 0.0 if t == "voix exacte" else h - 1 if "grave" in t else h + 1
        etat["voix_hauteur"] = max(-5.0, min(5.0, h))
        envoyer(cfg, f"🎚️ Voix réglée à {etat['voix_hauteur']:+.1f} demi-ton(s) par rapport à ta vraie voix "
                     f"(« voix exacte » = sans modification).", dry=dry)
        sauver(etat)
        return
    if t in ("voix homme", "voix femme", "voix naturelle"):
        etat["voix"], etat["voix_genre"] = "naturelle", ("femme" if t == "voix femme" else "homme")
        envoyer(cfg, f"🗣️ OK : voix naturelle ({etat['voix_genre']}) pour les prochains Reels. "
                     f"Autres choix : « voix homme », « voix femme », « ma voix », « voix robot ».", dry=dry)
        sauver(etat)
        return
    if t in ("voix robot", "voix synthese", "voix synthèse"):
        etat["voix"] = "piper"
        envoyer(cfg, "🤖 OK, retour à la voix de synthèse pour les prochains Reels.", dry=dry)
        sauver(etat)
        return
    if t in ("ma voix", "voix moi", "voix clone", "voix clonée"):
        import tts
        if tts.REF_ENC.exists():
            etat["voix"] = "clone"
            envoyer(cfg, "🎙️ OK, les prochains Reels seront faits avec ta voix.", dry=dry)
        else:
            envoyer(cfg, "🎙️ Envoie-moi d'abord un message vocal de 15-20 s (voir le texte à lire plus haut).", dry=dry)
        sauver(etat)
        return
    with VERROU:
        actifs = sorted((v for v in etat["produits"].values() if v["statut"] in ("attente", "photos")),
                        key=lambda v: (v["statut"] == "photos", v.get("t_oui", 0), v["t"]), reverse=True)
    if video:                                  # une vraie vidéo du produit : le Reel sera monté dessus
        with VERROU:
            recents = sorted(etat["produits"].values(), key=lambda v: max(v.get("t_oui", 0), v["t"]), reverse=True)
            cible = next((v for v in recents if v["statut"] in ("video", "photos", "attente", "fabrication")), None) or (
                recents[0] if recents else None)
            if t:                                  # légende de la vidéo (« lampe lune ») : le produit qu'elle nomme
                mots = set(re.findall(r"[a-zà-ÿ0-9]{4,}", t))
                notes = [(len(mots & set(re.findall(r"[a-zà-ÿ0-9]{4,}", ((v["c"].get("nom") or "") + " " + v["q"]).lower()))), v)
                         for v in recents]
                meilleur = max(notes, key=lambda x: x[0], default=(0, None))
                if meilleur[0]:
                    cible = meilleur[1]
        if not cible:
            envoyer(cfg, "🎞️ Envoie la vidéo juste après une proposition : elle servira à son Reel.", dry=dry)
        else:
            cible.setdefault("videos", []).append(video)
            nom = cible["c"].get("nom") or cible["q"]
            if cible["statut"] in ("photos", "reel", "video"):
                remplacement = bool(cible.get("liens")) and cible["statut"] == "reel"
                cible["statut"] = "fabrication"
                envoyer(cfg, f"🎞️ Vidéo reçue : je refais le Reel de « {nom} » avec (aperçu ici, pas publié)." if remplacement
                             else f"🎞️ Vidéo reçue : je monte le Reel de « {nom} » dessus.", dry=dry)
                lancer_reel(cfg, etat, _id(cible["q"]), dry, apercu=remplacement)
            else:
                envoyer(cfg, f"🎞️ Vidéo gardée pour le Reel de « {nom} ».", dry=dry)
        sauver(etat)
        return
    if re.search(r"amazon\.|amzn\.", t):
        envoyer(cfg, "🔗 Amazon bloque les robots, je ne peux pas lire la fiche. Le plus simple : enregistre l'écran "
                     "pendant que la vidéo de la fiche tourne, et envoie-moi l'enregistrement ici 🎞️", dry=dry)
        return
    if photo:
        cible = next((v for v in actifs if v["statut"] == "photos"), None)
        if cible:
            cible["photos"].append(photo)
            cible["statut"] = "fabrication"
            lancer_reel(cfg, etat, _id(cible["q"]), dry)
    elif DEMANDE.match(t) and len(t.split()) == 1:
        with VERROU:
            envoyer_lot(cfg, etat, candidats(etat), dry)
    elif t:                                    # tout le reste : une vraie conversation (cerveau.py), hors du fil d'écoute
        demander_ia(cfg, etat, texte, dry)
        return
    sauver(etat)


QUESTIONS: queue.Queue = queue.Queue()


def demander_ia(cfg, etat, texte, dry=False):
    """Un seul fil réfléchit à la fois : boutons et publications continuent pendant ce temps."""
    with VERROU:                 # Louis a répondu : la proposition en attente ne part plus sans son ✅
        for p in etat["produits"].values():
            if p["statut"] == "attente":
                p["sans_auto"] = True
        sauver(etat)
    QUESTIONS.put(texte)
    if dry:
        return _ia(cfg, etat, dry)
    if not any(getattr(f, "nom", "") == "ia" and f.is_alive() for f in FILS):
        f = threading.Thread(target=_ia, args=(cfg, etat, dry), daemon=True)
        f.nom = "ia"
        f.start()
        FILS.append(f)


def _ia(cfg, etat, dry):
    import cerveau
    while True:
        try:
            texte = QUESTIONS.get(timeout=0 if dry else 20)
        except queue.Empty:
            return
        try:
            token, chat = _bot(cfg)
            if not dry:
                base._telegram(token, "sendChatAction", {"chat_id": chat, "action": "typing"})
            with VERROU:
                copie = json.loads(json.dumps(etat))
            r = cerveau.penser(copie, films(), _id, texte, base.log)       # hors verrou : peut durer
            if not r:
                envoyer(cfg, "🤔 Je n'arrive pas à réfléchir là, tout de suite. Réessaie dans deux minutes, ou écris « pépites » "
                             "pour voir un film.", dry=dry)
                continue
            with VERROU:
                faits, apres = appliquer_ia(cfg, etat, r["actions"], dry)
                sauver(etat)
            message = "\n".join(x for x in [r["reponse"] if not r["actions"] else "", *faits] if x) or ("" if apres else "Je n'ai rien changé.")
            cerveau.retenir(texte, message or "(film proposé)")
            if message:
                envoyer(cfg, message, dry=dry)
            with VERROU:
                for f in apres:
                    f()
                sauver(etat)
        except Exception as e:
            base.log(f"Pépites : conversation impossible : {type(e).__name__}")       # journal public : pas de contenu


def appliquer_ia(cfg, etat, actions, dry):
    """Applique les demandes vérifiées. Les confirmations sont écrites ici, d'après ce qui a vraiment changé."""
    import cerveau
    cat = {c["mot"].upper(): c for c in films()}
    faits, apres = [], []
    for a in actions:
        n, c = a["nom"], cat.get(a["mot"])
        pid = _id(c["q"]) if c else None
        p = etat["produits"].get(pid) if pid else None
        libre = p is None or p["statut"] in ("attente", "erreur", "non")
        if c and not libre and n != "proposer":
            faits.append(f"⚠️ « {c['nom']} » est déjà {'publié' if p['statut'] == 'reel' else 'en cours'} : je n'y touche plus.")
        elif n == "proposer":
            if c and not libre:
                faits.append(f"« {c['nom']} » est déjà {'publié' if p['statut'] == 'reel' else 'en cours de publication'}.")
            elif c:
                apres.append(lambda pid=pid: soumettre(cfg, etat, [], dry, pid))
            else:
                apres.append(lambda: soumettre(cfg, etat, [], dry) or envoyer(cfg, SANS_FILM, dry=dry))
        elif n == "publier":
            if not p or p["statut"] == "non":
                apres.append(lambda pid=pid: soumettre(cfg, etat, [], dry, pid))
            else:
                p["sans_auto"] = True
                apres.append(lambda c=c, pid=pid: envoyer(cfg, f"Je publie « {c['nom']} » ? Appuie pour confirmer.",
                                                          [[{"text": "✅ Oui, publie", "callback_data": f"pp:oui:{pid}"}]], dry=dry))
        elif n == "ecarter":
            p = p or (_fiche_film(etat, c) if c else None)
            if p and p["statut"] != "non":
                p["statut"] = "non"
                faits.append(f"❌ « {c['nom']} » écarté.")
        elif n in ("prix", "legende"):
            if not p:
                p = _fiche_film(etat, c)
                apres.append(lambda pid=pid: soumettre(cfg, etat, [], dry, pid))   # montré avec sa modification
            p["sans_auto"] = True                    # modifié par la conversation : ne part plus sans un ✅
            if n == "prix":
                p["prix"] = f"{a['nombre']:.2f} €".replace(".", ",")
                marge = a["nombre"] - c["prix_achat"]
                faits.append(f"💶 « {c['nom']} » : {p['prix']}, soit {marge:.2f} € de marge.".replace(f"{marge:.2f}", f"{marge:.2f}".replace(".", ",")))
                if marge < 5:
                    faits.append("⚠️ C'est peu : l'achat coûte " + f"{c['prix_achat']:.2f}".replace(".", ",") + " €.")
            else:
                p["legende"] = a["texte"]
                faits.append(f"📝 Nouvelle légende de « {c['nom']} » :\n\n{a['texte']}\n\n(J'ajoute dessous le mot à commenter et les hashtags.)")
        elif n == "auto":
            etat["auto_publication"] = a["oui"]
            faits.append("⏰ OK : sans réponse de ta part après 2 h, je publie la proposition du soir." if a["oui"]
                         else "🔒 OK : plus rien ne part sans ton ✅.")
        elif n == "heure":
            etat["heure_soir"] = int(a["nombre"])
            faits.append(f"🕗 OK : la proposition du soir arrive à {int(a['nombre'])} h.")
        elif n == "pause":
            etat["pause"] = a["oui"]
            faits.append("⏸️ OK, je ne propose et ne publie plus rien tout seul. Écris « reprends » quand tu veux." if a["oui"] else "▶️ C'est reparti.")
        elif n == "idee":
            L = etat.setdefault("idees", [])
            if a["texte"] not in L:
                etat["idees"] = (L + [a["texte"]])[-8:]
            faits.append(f"🎬 Noté : un film sur « {a['texte']} ». Je te le propose ici dès qu'il est prêt, s'il est assez beau.")
        elif n == "gout":
            G = cerveau.gouts(etat)
            cerveau.garder_gouts(etat, (G + [a["texte"]])[-10:])
            faits.append(f"👍 Je retiens : {a['texte']}.")
        elif n == "oublier_gouts":
            etat.pop("gouts_enc", None)
            faits.append("🧹 J'ai tout oublié de tes préférences.")
    return faits, apres


def _fiche_film(etat, c):
    prix = prix_psycho(float(c.get("prix_revente") or c["prix_achat"] * 3))
    p = etat["produits"][_id(c["q"])] = {"q": c["q"], "statut": "attente", "prix": prix, "photos": [], "t": time.time(), "c": c}
    return p


TEXTE_VOIX = ("Lis ce texte naturellement, comme si tu parlais à un pote (15-20 s, endroit calme) :\n\n"
              "« Attends, regarde ce truc. Je l'ai trouvé cette semaine et franchement, je savais même pas que ça "
              "existait. Ça s'allume tout seul, ça change de couleur, et le prix est vraiment cool. Si tu le veux, "
              "écris-moi en message, j'envoie partout en France. »")


def enregistrer_voix(cfg, etat, file_id: str, duree: float, dry=False):
    import tts
    if duree and duree < 8:
        envoyer(cfg, "🎙️ Un peu court : il me faut 10 à 20 secondes.\n\n" + TEXTE_VOIX, dry=dry)
        return
    try:
        with tempfile.TemporaryDirectory() as d:
            f = telecharger_photo(cfg, file_id, Path(d))
            if not f:
                raise RuntimeError("fichier introuvable")
            tts.enregistrer_reference(f)
        etat["voix"] = "clone"
        sauver(etat)
        envoyer(cfg, "🎙️ Voix enregistrée (chiffrée, jamais en clair sur GitHub) ! Les prochains Reels seront "
                     "faits avec ta voix clonée, légèrement modifiée (un peu plus grave). Réglages : « voix plus grave », "
                     "« voix plus aiguë », « voix exacte », « voix robot ».", dry=dry)
    except Exception as e:
        base.log(f"Pépites : voix non enregistrée : {e!r}")
        envoyer(cfg, f"🎙️ Je n'ai pas réussi à enregistrer ta voix ({str(e)[:120]}). Réessaie ?", dry=dry)


def publication_auto(cfg, etat, dry):
    """« Publie toujours la meilleure idée » : si la proposition du soir reste sans réponse AUTO_DELAI,
    elle est validée toute seule (une fois par jour, jamais après une série de refus terminée)."""
    if etat.get("pause") or not etat.get("auto_publication", True):   # choix de Louis (26/12) ; il peut le couper en le disant au bot
        return
    jour = datetime.now().strftime("%Y-%m-%d")
    if etat.get("auto_jour") == jour or etat.get("lot_jour") != jour:
        return
    debut_jour = datetime.now().replace(hour=0, minute=0, second=0).timestamp()
    produits = list(etat["produits"].items())
    if any(p.get("t_oui", 0) > debut_jour for _, p in produits):      # déjà un ✅ aujourd'hui
        etat["auto_jour"] = jour
        return
    attente = sorted(((pid, p) for pid, p in produits if p["statut"] == "attente" and p["t"] > debut_jour and not p.get("sans_auto")),
                     key=lambda x: -x[1]["t"])
    if not attente or time.time() - attente[0][1]["t"] < AUTO_DELAI:
        return
    pid, p = attente[0]
    etat["auto_jour"] = jour
    envoyer(cfg, f"⏰ Pas de réponse depuis 2 h : je valide « {p['c'].get('nom') or p['q']} » et je publie.", dry=dry)
    _, owner = _bot(cfg)
    traiter_update(cfg, etat, {"callback_query": {"id": "", "from": {"id": owner}, "auto": True,
                                                  "message": {"message_id": p.get("msg")},
                                                  "data": f"pp:oui:{pid}"}}, dry)


def a_une_video(p: dict) -> bool:
    """Une vraie vidéo du produit est-elle déjà dans la bibliothèque ?"""
    try:
        biblio = json.loads(Path(VIDEOS).read_text())
    except Exception:
        return False
    if p["c"].get("film") or biblio.get(_id(p["q"]), {}).get("videos"):
        return True
    m = re.search(r"/item/(\d+)\.html", (p.get("ali") or {}).get("url") or p["c"].get("ali_url") or "")
    return bool(m) and any(m.group(1) in e.get("pids", []) and e.get("videos") for e in biblio.values())


def taches(cfg, etat, dry):
    """Travail de fond : découverte Dealabs (toutes les 2 h), lot de 20 h, entretien du jeton Instagram."""
    with VERROU:
        en_retard = [pid for pid, p in etat["produits"].items()
                     if p["statut"] == "video" and time.time() - p.get("t_video", 0) > 15 * 60]
        for pid in en_retard:
            etat["produits"][pid]["statut"] = "fabrication"
    for pid in en_retard:
        envoyer(cfg, f"⏰ Pas de vidéo reçue : je monte « {etat['produits'][pid]['c'].get('nom') or etat['produits'][pid]['q']} » "
                     f"avec les photos.", dry=dry)
        lancer_reel(cfg, etat, pid, dry)
    if time.time() - etat.get("decouverte_t", 0) > 2 * 3600 and not any(
            getattr(f, "nom", "") == "decouverte" and f.is_alive() for f in FILS):
        def dec():
            try:
                with VERROU:
                    copie = {"decouvertes": list(etat.get("decouvertes", [])), "produits": dict(etat["produits"]),
                             "decouverte_t": etat.get("decouverte_t", 0), "ali": dict(etat.get("ali", {})),
                             "theme_ali": etat.get("theme_ali", 0)}
                decouvrir(copie)
                decouvrir_ali(copie)
                enrichir(copie)
                with VERROU:
                    etat["decouvertes"], etat["decouverte_t"] = copie["decouvertes"], copie["decouverte_t"]
                    etat.setdefault("ali", {}).update(copie["ali"])
                    etat["theme_ali"] = copie["theme_ali"]
                    sauver(etat)
            except Exception as e:
                base.log(f"Pépites : découverte impossible : {e!r}")
        f = threading.Thread(target=dec, daemon=True)
        f.nom = "decouverte"
        f.start()
        FILS.append(f)
    jour = datetime.now().strftime("%Y-%m-%d")
    if not etat.get("pause") and datetime.now().hour >= etat.get("heure_soir", HEURE_SOIR) and etat.get("lot_jour") != jour:
        with VERROU:
            etat["lot_jour"] = jour
            envoyer_lot(cfg, etat, candidats(etat), dry)
            sauver(etat)
    publication_auto(cfg, etat, dry)
    essais = base.load_json(FILMS / "deja_vus.json", {})
    for i in list(etat.get("idees", [])):            # les films que Louis a demandés : prêts, déjà faits, ou introuvables
        c = next((c for c in reversed(films()) if c.get("demande") == i), None)
        if not c and essais.get(f"demande {i}", 0) < 3:
            continue
        with VERROU:
            etat["idees"].remove(i)
            if not c:
                envoyer(cfg, f"🎬 « {i} » : trois essais, aucun film assez beau. Propose-moi un autre objet.", dry=dry)
            elif _id(c["q"]) in etat["produits"]:
                envoyer(cfg, f"🎬 Le film « {i} » existe déjà : « {c['nom']} ». Écris « montre {c['mot'].lower()} ».", dry=dry)
            else:
                envoyer(cfg, f"🎬 Ton film « {i} » est prêt :", dry=dry)
                soumettre(cfg, etat, [], dry, _id(c["q"]))
            sauver(etat)
    if not dry and time.time() - etat.get("dm_t", 0) > 120:        # messages privés Instagram (si reliés à Zernio)
        etat["dm_t"] = time.time()
        try:
            import dm
            dm.relever(etat, lambda txt: envoyer(cfg, txt), base.log)
        except Exception as e:
            base.log(f"DM Instagram : relève impossible : {e!r}"[:300])
    if not dry and time.time() - etat.get("com_t", 0) > 300:        # commentaires « LAMPE » -> à toi d'envoyer le -10 %
        etat["com_t"] = time.time()
        try:
            import commentaires
            commentaires.relever(etat, lambda txt, b=None: envoyer(cfg, txt, b), base.log)
        except Exception as e:
            base.log(f"Commentaires : relève impossible : {e!r}"[:300])
    if not dry and datetime.now().hour >= 21 and etat.get("bilan_jour") != jour:
        etat["bilan_jour"] = jour
        try:
            bilan_videos(cfg, etat)
        except Exception as e:
            base.log(f"Pépites : bilan TikTok impossible : {e!r}")
    if not dry and time.time() - etat.get("jeton_t", 0) > 86400:
        etat["jeton_t"] = time.time()
        try:
            import instagram
            instagram.entretien_jeton(base.log)
        except Exception as e:
            base.log(f"Instagram : entretien du jeton impossible : {e!r}")


def bilan_videos(cfg, etat):
    """Chaque soir : vues et likes des vidéos TikTok, mémorisés par produit (pour apprendre ce qui marche)."""
    import tiktok
    if not tiktok.actif():
        return
    st = tiktok.stats()
    lignes = []
    for pid, p in etat["produits"].items():
        lien = (p.get("liens") or {}).get("TikTok")
        if lien and lien in st:
            p["perf"] = st[lien]
            lignes.append((st[lien]["vues"], f"• {p['q']} : {st[lien]['vues']:,} vues · {st[lien]['likes']:,} ❤️"
                           .replace(",", " ")))
    if lignes:
        lignes.sort(reverse=True)
        envoyer(cfg, "📊 Bilan TikTok du jour\n" + "\n".join(l for _, l in lignes[:10]))
        sauver(etat)


def _signature_code() -> str:
    """Empreinte du contenu du code (la date des fichiers change à chaque synchronisation git)."""
    h = hashlib.sha256()
    for f in ("pepites_agent.py", "cerveau.py", "dm.py", "commentaires.py", "videos_produits.json", "films/catalogue.json", "ugc.py", "ambiance.py", "reel.py", "montage.py", "musique.py", "tts.py", "aliexpress.py", "instagram.py", "tiktok.py"):
        try:
            h.update((base.BASE / f).read_bytes())
        except OSError:
            pass
    return h.hexdigest()


def ecouter(cfg, etat, duree: float, dry=False):
    """Reste branché sur Telegram (attente longue) : chaque appui est traité dans la seconde."""
    token, _ = _bot(cfg)
    fin, code = time.time() + duree, _signature_code()
    offset = None
    base.log(f"Pépites : à l'écoute pendant {duree / 60:.0f} min.")
    while time.time() < fin:
        taches(cfg, etat, dry)
        try:
            data = {"timeout": int(max(1, min(25, fin - time.time()))),
                    "allowed_updates": '["message","callback_query"]'}
            if offset:
                data["offset"] = offset
            ups = base._telegram(token, "getUpdates", data).get("result", [])
        except Exception as e:
            base.log(f"Pépites : Telegram injoignable : {e!r}")
            time.sleep(5)
            continue
        if ups:      # confirmé à Telegram avant d'agir : rien n'est traité deux fois après un redémarrage
            offset = ups[-1]["update_id"] + 1
            try:
                base._telegram(token, "getUpdates", {"offset": offset, "timeout": 0, "limit": 1})
            except Exception:
                pass
        for u in ups:
            try:
                traiter_update(cfg, etat, u, dry)
            except Exception as e:
                base.log(f"Pépites : message non traité : {e!r}")
        if _signature_code() != code and not any(f.is_alive() for f in FILS):   # recherche ou Reel en cours : on attend
            base.log("Pépites : nouveau code reçu, redémarrage de l'écoute.")
            break
    for f in FILS:
        f.join(timeout=300 if getattr(f, "nom", "") == "decouverte" else 600)
    with VERROU:
        sauver(etat)


def main():
    dry = "--dry-run" in sys.argv
    cfg = base.load_config()
    if not dry and not _bot(cfg)[0]:
        return
    etat = base.load_json(ETAT, {"produits": {}})
    etat.setdefault("produits", {})
    # un passage interrompu pendant un montage : on le relance
    for pid, p in etat["produits"].items():
        if p.get("statut") == "fabrication" and time.time() - p.get("t_oui", 0) < 3600:
            lancer_reel(cfg, etat, pid, dry)
        elif p.get("statut") == "fabrication":       # abandonné depuis plus d'une heure : on le libère
            p["statut"] = "reel" if p.get("liens") else "erreur"
    if "--soumettre" in sys.argv:
        envoyer_lot(cfg, etat, candidats(etat), dry)
    if "--ecoute" in sys.argv:
        ecouter(cfg, etat, float(sys.argv[sys.argv.index("--ecoute") + 1]), dry)
    else:
        ecouter(cfg, etat, 1, dry)
    if not dry:
        sauver(etat)


if __name__ == "__main__":
    main()
