#!/usr/bin/env python3
"""
Agent Pépites : te soumet chaque soir à 20 h (ou dès que tu écris « pépites »), le lot du jour un objet qui peut devenir viral,
sur le bot Telegram Pépites (distinct du bot Revente), avec deux boutons ✅ / ❌.

  ✅  → il te demande 1 à 3 captures du produit (Amazon), puis fabrique le Reel dès que tu
        écris « go » (ou tout seul 3 h plus tard, en texte animé s'il n'a pas de photo) ;
        il t'envoie la vidéo, la légende, les hashtags et un prompt pour un générateur vidéo IA.
  ❌  → produit écarté.
  « prix 24,90 » → change le prix affiché du produit en cours.

Candidats : pepites_candidats.json (recherche de produits viraux, triés par score).
Usage : python3 pepites_agent.py [--dry-run] [--soumettre]
"""
import hashlib
import json
import mimetypes
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

import boite
import ps5_watcher as base

CANDIDATS = base.BASE / "pepites_candidats.json"
ETAT = base.BASE / "pepites_etat.json"
HEURE_SOIR = 20          # le lot du jour part à 20 h
MAX_NON = 5              # après 5 « Non » d'affilée, on s'arrête jusqu'à la prochaine demande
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
PRIX_MAX_DECOUVERTE, TEMP_MIN_DECOUVERTE = 35, 60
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
    """Ajoute à etat["decouvertes"] les objets à moins de 35 € qui chauffent sur Dealabs."""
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


def envoyer(cfg, texte: str, boutons: list | None = None, dry=False):
    if dry:
        print(texte, boutons or "")
        return
    token, chat = _bot(cfg)
    data = {"chat_id": chat, "text": texte, "disable_web_page_preview": "true"}
    if boutons:
        data["reply_markup"] = json.dumps({"inline_keyboard": boutons})
    base._telegram(token, "sendMessage", data)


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
    with urllib.request.urlopen(req, timeout=120) as r:
        json.loads(r.read())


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


def soumettre(cfg, etat, cands, dry):
    deja = set(etat["produits"])
    for c in cands:
        if _id(c["q"]) in deja:
            continue
        pid = _id(c["q"])
        prix = prix_psycho(float(c.get("prix_revente") or (c.get("prix_achat") or 10) * 3))
        etat["produits"][pid] = {"q": c["q"], "statut": "attente", "prix": prix, "photos": [], "t": time.time(),
                                 "c": c}
        achat = c.get("prix_achat")
        amazon = "https://www.amazon.fr/s?k=" + urllib.parse.quote_plus(c.get("recherche_amazon") or c["q"])
        texte = "\n".join(x for x in [
            f"💎 Pépite" + (f" (essai {etat.get('serie_non', 0) + 1}/{MAX_NON})" if etat.get("serie_non") else "")
            + (" · 🆕 repérée aujourd'hui" if c.get("url") else ""),
            f"{c.get('nom') or c['q'].capitalize()}",
            f"🛒 Achat ~{achat:.0f} € · prix conseillé {prix}" + (f" (×{float(prix.split()[0].replace(',', '.')) / achat:.1f})" if achat else ""),
            f"🔥 Pourquoi : {c.get('pourquoi', '')}",
            f"🎬 Idée de Reel : {c.get('idee_reel', '')}" if c.get("idee_reel") else "",
            f"⭐ Potentiel : {c.get('score', '?')}/10",
            "✅ = je lance le Reel · ❌ = une autre · « prix 24,90 » pour changer le prix",
        ] if x)
        envoyer(cfg, texte, [[{"text": "✅ Oui", "callback_data": f"pp:oui:{pid}"},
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
    restantes = sum(1 for c in cands if _id(c["q"]) not in etat["produits"])
    envoyer(cfg, f"🔎 Recherche continue — {datetime.now():%d/%m %H:%M}\n"
                 f"• {len(neuves)} gadget(s) repéré(s) sur Dealabs depuis la dernière fois\n"
                 f"• {restantes} pépite(s) en réserve, triées par potentiel\n"
                 f"Voici la meilleure. ❌ = je t'en propose une autre (jusqu'à {MAX_NON}).", dry=dry)
    etat["serie_non"] = 0
    pid = soumettre(cfg, etat, cands, dry)
    etat["dernier_lot"] = time.time()
    if pid:
        base.log(f"Pépites : « {etat['produits'][pid]['q']} » soumis.")


def fabriquer_reel(cfg, p: dict, dry: bool):
    c = p["c"]
    nom = c.get("nom") or c["q"].capitalize()
    accroche = c.get("accroche") or "Le gadget que personne ne connaît encore"
    atouts = c.get("atouts") or [c.get("pourquoi", "")[:60]]
    with tempfile.TemporaryDirectory() as d:
        photos = [x for x in (telecharger_photo(cfg, f, Path(d)) for f in p["photos"][:3]) if x] if not dry else []
        if not photos and c.get("image"):
            try:
                dest = Path(d) / "produit.jpg"
                req = urllib.request.Request(c["image"], headers={"User-Agent": base.UA})
                with urllib.request.urlopen(req, timeout=30) as r:
                    dest.write_bytes(r.read())
                photos = [str(dest)]
            except Exception as e:
                base.log(f"Pépites : image Dealabs illisible : {e!r}")
        sortie = str(Path(d) / "reel.mp4")
        subprocess.run([sys.executable, str(base.BASE / "reel.py"), sortie, nom, accroche, "|".join(atouts),
                        p["prix"], *photos], check=True)
        cat = next((k for k in HASHTAGS if k and k in (c.get("categorie") or "")), "")
        legende = (f"{accroche} 👀\n{nom} — {p['prix']}\n💌 Écris « PÉPITE » en DM · envoi partout en France\n"
                   f"{HASHTAGS[cat]}")
        if dry:
            print("Reel :", sortie, "\n", legende)
            return
        lien_ig = publier_instagram(sortie, legende, p)
        texte = (f"✅ Publié sur Instagram : {lien_ig}\n\n" if lien_ig else "🎬 Ton Reel est prêt.\n") + \
            ("Pour TikTok : appuie longuement sur la vidéo → Enregistrer, puis publie-la avec un son tendance "
             "et la légende du message suivant." if lien_ig else
             "1. Appuie longuement sur la vidéo → Enregistrer\n2. Publie-la sur Instagram et TikTok avec un son "
             "tendance\n3. Colle la légende du message suivant")
        boutons = [[{"text": "📲 TikTok", "url": "https://www.tiktok.com/upload"}]]
        if lien_ig:
            boutons[0].insert(0, {"text": "👀 Voir le Reel", "url": lien_ig})
        else:
            boutons[0].insert(0, {"text": "📲 Instagram", "url": "https://www.instagram.com/"})
        envoyer_video(cfg, sortie, texte, boutons)
    envoyer(cfg, "📝 Légende à copier :\n\n" + legende)


def publier_instagram(video: str, legende: str, p: dict) -> str | None:
    """Héberge la vidéo (release GitHub publique « reels ») puis la publie sur @pepites.drop."""
    import instagram
    if not all(instagram.config()):
        return None
    nom = f"{_id(p['q'])}-{int(time.time())}.mp4"
    try:
        depot = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                               capture_output=True, text=True, check=True, cwd=base.BASE).stdout.strip()
        subprocess.run(["gh", "release", "view", "reels"], capture_output=True, cwd=base.BASE).returncode == 0 or \
            subprocess.run(["gh", "release", "create", "reels", "--title", "Reels publiés",
                            "--notes", "Vidéos publiées sur @pepites.drop"], check=True, cwd=base.BASE)
        dest = Path(video).with_name(nom)
        Path(video).rename(dest)
        subprocess.run(["gh", "release", "upload", "reels", str(dest), "--clobber"], check=True, cwd=base.BASE)
        dest.rename(video)
        url = f"https://github.com/{depot}/releases/download/reels/{nom}"
        lien = instagram.publier_reel(url, legende)
        p["instagram"] = lien
        base.log(f"Pépites : Reel publié sur Instagram ({lien}).")
        return lien or "https://www.instagram.com/pepites.drop/"
    except Exception as e:
        base.log(f"Pépites : publication Instagram impossible : {e!r}")
        p["erreur_ig"] = str(e)[:200]
        return None


CANDS_COURANTS: list = []


def traiter_boite(cfg, etat, dry):
    items = boite.prendre(cfg, bot="pepites", filtre=lambda i: (i["type"] == "bouton" and i["data"].startswith("pp:")) or
                          i["type"] == "photo" or (i["type"] == "texte" and re.match(
                              r"^(go|prix\s*[\d.,]+|oui|non)\b", i["texte"].lower()) or DEMANDE.match(i["texte"].lower())))
    # le dernier produit validé (✅) passe en premier : c'est lui qui reçoit photos, « go » et « prix »
    actifs = sorted(((k, v) for k, v in etat["produits"].items() if v["statut"] in ("attente", "photos")),
                    key=lambda kv: (kv[1]["statut"] == "photos", kv[1].get("t_oui", 0), kv[1]["t"]), reverse=True)
    for it in items:
        if it["type"] == "bouton":
            _, choix, pid = it["data"].split(":")
            p = etat["produits"].get(pid)
            if not p:      # proposition oubliée (passage interrompu) : on la retrouve dans les candidats
                c = next((c for c in CANDS_COURANTS if _id(c["q"]) == pid), None)
                if not c:
                    if choix == "non":
                        etat["suivant"] = True
                    continue
                p = etat["produits"][pid] = {"q": c["q"], "statut": "attente", "photos": [], "t": time.time(), "c": c,
                                             "prix": prix_psycho(float(c.get("prix_revente") or (c.get("prix_achat") or 10) * 3))}
            if p["statut"] != "attente":
                continue
            if choix == "non":
                p["statut"] = "non"
                etat["serie_non"] = etat.get("serie_non", 0) + 1
                if etat["serie_non"] < MAX_NON:
                    etat["suivant"] = True          # on en propose un autre tout de suite
                else:
                    etat["serie_non"] = 0
                    envoyer(cfg, f"❌ {MAX_NON} refus d'affilée : j'arrête pour cette fois. "
                                 f"Écris « pépites » quand tu veux reprendre.", dry=dry)
            else:
                etat["serie_non"] = 0
                p.update(statut="photos", t_oui=time.time())
                if p["c"].get("image"):
                    p["go"] = True
                    envoyer(cfg, f"✅ « {p['q']} » validé à {p['prix']}. 🎬 Je fabrique le Reel, il arrive "
                                 f"dans 1 à 2 minutes.", dry=dry)
                else:
                    envoyer(cfg, f"✅ « {p['q']} » validé à {p['prix']}.\n📸 Envoie-moi juste 1 capture du "
                                 f"produit (bouton Amazon ou Google Shopping ci-dessus, puis capture d'écran) : "
                                 f"le Reel part tout seul une minute après. Tu peux en mettre jusqu'à 3.", dry=dry)
        elif it["type"] == "photo":
            cible = next((v for k, v in actifs if v["statut"] == "photos"), None)
            if cible:
                cible["photos"].append(it["file_id"])
                cible["t_photo"] = time.time()
        elif DEMANDE.match(it["texte"].lower()):
            etat["demande"] = True
        else:
            t = it["texte"].lower()
            cible = actifs[0][1] if actifs else None
            if not cible:
                continue
            if t.startswith("prix"):
                v = float(re.search(r"[\d.,]+", t).group().replace(",", "."))
                cible["prix"] = f"{v:.2f} €".replace(".", ",")
                envoyer(cfg, f"💶 Prix de « {cible['q']} » : {cible['prix']}", dry=dry)
            elif t.startswith("go"):
                cible["go"] = True
            elif t.startswith(("oui", "non")) and cible["statut"] == "attente":
                it2 = {"type": "bouton", "data": f"pp:{t[:3]}:{_id(cible['q'])}"}
                items.append(it2)
    # Reels à fabriquer
    for pid, p in etat["produits"].items():
        pret = p.get("go") or len(p["photos"]) >= 3 or (p["photos"] and time.time() - p.get("t_photo", 0) > 50)
        if p["statut"] == "photos" and (pret or time.time() - p.get("t_oui", 0) > DELAI_PHOTOS):
            try:
                fabriquer_reel(cfg, p, dry)
                p["statut"] = "reel"
            except Exception as e:
                base.log(f"Pépites : Reel impossible pour {p['q']} : {e!r}")
                p["statut"] = "erreur"


def main():
    dry = "--dry-run" in sys.argv
    cfg = base.load_config()
    if not dry and not _bot(cfg)[0]:
        return
    etat = base.load_json(ETAT, {"produits": {}, "jour": "", "creneaux": []})
    cands = sorted(base.load_json(CANDIDATS, []), key=lambda c: -(c.get("score") or 0))
    CANDS_COURANTS[:] = cands + etat.get("decouvertes", [])
    traiter_boite(cfg, etat, dry)
    try:
        decouvrir(etat)
    except Exception as e:
        base.log(f"Pépites : découverte impossible : {e!r}")
    # les découvertes fraîches passent devant la liste de recherche si elles sont aussi bien notées
    cands = sorted(etat.get("decouvertes", []) + cands, key=lambda c: -(c.get("score") or 0))
    jour, heure = datetime.now().strftime("%Y-%m-%d"), datetime.now().hour
    soir = heure >= HEURE_SOIR and etat.get("lot_jour") != jour
    if soir or etat.pop("demande", False) or "--soumettre" in sys.argv:
        etat.pop("suivant", None)
        envoyer_lot(cfg, etat, cands, dry)
        if soir:
            etat["lot_jour"] = jour
    elif etat.pop("suivant", False):
        soumettre(cfg, etat, cands, dry)
    if not dry:
        try:
            import instagram
            instagram.entretien_jeton(base.log)
        except Exception as e:
            base.log(f"Instagram : entretien du jeton impossible : {e!r}")
        ETAT.write_text(json.dumps(etat, ensure_ascii=False, indent=0))
        boite.purger(bot="pepites")


if __name__ == "__main__":
    main()
