#!/usr/bin/env python3
"""
Agent Leboncoin + Vinted : lit dans ton Gmail les alertes de tes recherches sauvegardées
Leboncoin et Vinted, apprend le prix habituel de chaque recherche (médiane des annonces vues),
et t'envoie sur Telegram les annonces nettement sous ce prix.

- N'aspire pas Leboncoin : il lit uniquement les e-mails que Leboncoin t'envoie.
- N'achète rien, ne contacte personne : il signale, tu décides.
- Ne modifie pas ta boîte mail (lecture seule, les e-mails restent non lus).
- Le dépôt GitHub étant public, l'historique est enregistré sous forme anonymisée
  (empreintes) : ni le nom de tes recherches ni les annonces n'y apparaissent en clair.

Usage :
  python3 leboncoin_agent.py            # une passe
  python3 leboncoin_agent.py --dry-run  # affiche sans envoyer ni enregistrer
"""
import email
import hashlib
import html
import imaplib
import json
import re
import statistics
import sys
import time
from email.header import decode_header

import comparables as comp
import ps5_watcher as base

STATE = base.BASE / "leboncoin_stats.json"
SEUIL = 0.75          # alerte si prix <= 75 % du prix habituel de la recherche
MIN_HISTO = 8         # nombre d'annonces nécessaires avant de juger un prix
MARGE_MIN = 20        # € d'écart minimum avec le prix habituel
JOURS = 3             # e-mails des 3 derniers jours

# Annonces écartées : accessoires, pièces, objets en panne, demandes d'achat (« recherche PS5 »)...
# elles fausseraient le prix habituel et déclencheraient de fausses bonnes affaires.
HORS_SUJET = re.compile(r"\b(boite vide|boitier|coque|housse|chargeur|cable|hs|panne|pieces?|cass[ée]e?|bloqu[ée]e?|"
                        r"icloud|r[ée]plique|replica|faux|fake|cherche|recherche|ach[eè]te|verre|sticker|skin|[ée]tui|"
                        r"sacoche|bracelet|support|socle|t[ée]l[ée]commande|[ée]cran seul|location|[ée]change|"
                        r"pour pi[eè]ces|d[ée]fectueu[sx]e?|ne s.allume|sans manette|manette seule)\b", re.I)

def h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:16]

def decode(s: str) -> str:
    return "".join(x.decode(c or "utf-8", "replace") if isinstance(x, bytes) else x
                   for x, c in decode_header(s or ""))

def nom_depuis_sujet(sujet: str) -> str:
    m = re.match(r"\s*(.+?)\s*:\s*\d+\s+nouve", sujet)          # « iphone 13 : 2 nouveaux résultats »
    if m:
        return m.group(1)
    m = re.search(r'[«"“]\s*([^»"”]+?)\s*[»"”]', sujet)
    return m.group(1) if m else re.sub(r"(?i)^.*?(annonces?|alerte)\s*(pour|:)?\s*", "", sujet).strip() or sujet

def parse_alert(html_body: str) -> tuple[str, list[dict]]:
    """Renvoie (nom de la recherche, annonces [{id, titre, prix, lieu}])."""
    b = html_body[html_body.find("<body"):]
    b = re.sub(r"<(style|head)[^>]*>.*?</\1>", "", b, flags=re.S)
    t = re.sub(r'<a[^>]+href="[^"]*?/(?:vi|ad/[a-z_]+)/(\d+)[^"]*"[^>]*>', r" [[AD \1]] ", b)
    t = html.unescape(re.sub(r"<[^>]+>", "|", t))
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"(\s*\|\s*)+", " | ", t)
    m = re.search(r'Voir les? r[ée]sultats? : "([^"]+)"', t)
    recherche = m.group(1) if m else "?"
    ads = []
    for ad_id, bloc in re.findall(r"\[\[AD (\d+)\]\](.*?)(?=\[\[AD |\Z)", t, re.S):
        champs = [c.strip() for c in bloc.split("|") if c.strip()]
        if len(champs) < 2:
            continue
        prix = next((base.parse_price(c) for c in champs if re.fullmatch(r"[\d\s  .,]+€", c)), None)
        if prix is None:
            continue
        lieu = next((c for c in champs if re.search(r"\b\d{5}\b", c)), "")
        ads.append({"id": ad_id, "titre": champs[0], "prix": prix, "lieu": lieu})
    return recherche, ads

def parse_vinted(html_body: str, sujet: str) -> tuple[str, list[dict]]:
    """Alerte de recherche Vinted : liens /items/<id>-<titre>, prix le plus proche après le lien.
    Format déduit des liens Vinted : à confirmer sur la première vraie alerte reçue."""
    b = re.sub(r"<(style|head)[^>]*>.*?</\1>", "", html_body, flags=re.S)
    t = re.sub(r'<a[^>]+href="[^"]*?vinted\.[a-z.]+/items/(\d+)(?:-([a-z0-9-]+))?[^"]*"[^>]*>', r" [[VT \1 \2]] ", b)
    t = html.unescape(re.sub(r"<[^>]+>", "|", t))
    t = re.sub(r"\s+", " ", t)
    ads, vus = [], set()
    for ad_id, slug, bloc in re.findall(r"\[\[VT (\d+) ([a-z0-9-]*)\]\](.*?)(?=\[\[VT |\Z)", t, re.S):
        if ad_id in vus:
            continue
        m = re.search(r"(\d[\d\s  ]*(?:[,.]\d{1,2})?)\s?€", bloc)
        if not m:
            continue
        vus.add(ad_id)
        titre = slug.replace("-", " ").strip() or next((c.strip() for c in bloc.split("|") if c.strip()), "")
        ads.append({"id": "vt" + ad_id, "titre": titre[:90], "prix": base.parse_price(m.group(1)), "lieu": "",
                    "url": f"https://www.vinted.fr/items/{ad_id}"})
    rech = re.sub(r"(?i)^.*?(recherche|search)\s*[:«\"]?\s*", "", sujet).strip(" »\"") or sujet
    return "Vinted · " + rech[:60], ads

LIBELLE = "Alertes revente"

def ranger(M, num):
    """Sort l'alerte de la boîte de réception, la marque comme lue et la range dans le libellé
    « Alertes revente » (rien n'est supprimé ; l'e-mail reste lisible par l'agent)."""
    try:
        M.store(num, "+X-GM-LABELS", f'"{LIBELLE}"')
        M.store(num, "-X-GM-LABELS", "\\Inbox")
        M.store(num, "+FLAGS", "\\Seen")   # marqué comme lu : aucune pastille, aucune notification
    except Exception as e:
        base.log(f"Alertes : rangement impossible : {e!r}")

def lire_alertes(cfg: dict, tout: bool = False) -> list[tuple[str, list[dict]]]:
    """Par défaut, seulement les alertes pas encore traitées (pas encore rangées) : appelé chaque minute,
    l'agent ne retélécharge pas des centaines d'e-mails (Gmail limite le volume IMAP par jour).
    tout=True : toutes les alertes des derniers jours (point d'étape horaire, pour les noms des recherches)."""
    e = cfg["email"]
    M = imaplib.IMAP4_SSL("imap.gmail.com", ssl_context=base.SSL_CTX)
    M.login(e["from"], e["password"])
    try:
        M.create(f'"{LIBELLE}"')          # crée le libellé s'il n'existe pas (sinon : erreur ignorée)
    except Exception:
        pass
    try:
        # « Tous les messages » : les alertes peuvent être rangées dans un onglet ou un libellé
        for box in ('"[Gmail]/Tous les messages"', '"[Gmail]/All Mail"', "INBOX"):
            if M.select(box, readonly=False)[0] == "OK":
                break
        out = []
        for source, requete in (("lbc", f'"from:alerte@recherche.leboncoin.fr newer_than:{JOURS}d"'),
                                ("vinted", f'"from:vinted newer_than:{JOURS}d"')):
            if not tout:
                requete = requete[:-1] + f' -label:{LIBELLE.lower().replace(" ", "-")}"'
            typ, data = M.search(None, "X-GM-RAW", requete)
            for num in data[0].split():
                typ, msg_data = M.fetch(num, "(BODY.PEEK[])")   # PEEK : l'e-mail reste non lu
                msg = email.message_from_bytes(msg_data[0][1])
                sujet = decode(msg["Subject"])
                if source == "lbc" and ("nouve" not in sujet.lower() or "appareil" in sujet.lower()):
                    continue
                if source == "vinted" and re.search(r"(?i)offre|commande|colis|paiement|vérifi|conditions|message", sujet):
                    continue                                            # pas les e-mails de compte
                for part in msg.walk():
                    if part.get_content_type() == "text/html":
                        corps = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                        rech, ads = parse_alert(corps) if source == "lbc" else parse_vinted(corps, sujet)
                        if rech == "?":
                            rech = nom_depuis_sujet(sujet)
                        if not ads:   # format inattendu : on le signale (sans contenu, le journal est public)
                            base.log(f"Alertes : e-mail {source} sans annonce lisible ({len(corps)} caractères)")
                        if ads:
                            out.append((rech, ads))
                        break
                if not tout:
                    ranger(M, num)   # toute alerte, lisible ou non, quitte la boîte de réception
        return out
    finally:
        M.logout()

def lien(ad: dict) -> str:
    return ad.get("url") or f"https://www.leboncoin.fr/vi/{ad['id']}.htm"

def message(rech: str, ad: dict, ref: dict | None, sig: str, mod: str | None = None,
            vt: dict | None = None) -> str:
    lignes = [("🟢" if rech.startswith("Vinted") else "🟠 Leboncoin ·") + f" bonne affaire sur « {rech} »",
              f"{ad['titre']}"]
    if vt:
        gain = vt["ref"] - ad["prix"]
        lignes += [f"💶 {ad['prix']:.0f} € · se revend ~{vt['ref']:.0f} € sur Vinted → +{gain:.0f} € possibles",
                   f"🟢 Vinted : {vt['ref']:.0f} € = un des moins chers parmi {vt['n']} annonces « {vt['modele']} » "
                   + ("neuves" if vt["neuf"] else "en très bon état")
                   + f" (milieu du marché : {vt['mediane']:.0f} €)"]
    if ref:
        mediane = ref["mediane"]
        autres = ", ".join(f"{p:.0f} €" for p in ref["moins_cheres"])
        lignes.append(f"🔍 Leboncoin : ~{mediane:.0f} € pour {ref['n']} annonces similaires"
                      + (f" de « {mod} »" if mod else "")
                      + f" ({comp.decrire(sig)}) ; les moins chères vues : {autres}")
    return "\n".join(lignes + [
        f"📍 {ad['lieu']}" if ad["lieu"] else "",
        f"🔗 {lien(ad)}",
        "ℹ️ Vérifie l'état, la facture et le vendeur avant d'acheter.",
        "⚠️ Marque très contrefaite : exige facture, étiquettes et photos des coutures avant de payer."
        if re.search(r"moncler|canada goose|stone island|burberry|cp company|arcteryx|supreme|yeezy|jordan|dunk|"
                     r"jacquemus|ami paris|kenzo|ralph lauren|lacoste|the north face", comp.norm(ad["titre"])) else "",
    ]).replace("\n\n", "\n")

RAPPORT_TOUTES = 3600   # pendant l'apprentissage : un point d'étape par heure

BOUTON = "🔄 Point sur le marché"
CLAVIER = json.dumps({"keyboard": [[{"text": BOUTON}]], "resize_keyboard": True, "is_persistent": True})

def demandes_point(cfg) -> bool:
    """Le bouton « 🔄 Point sur le marché » (ou n'importe quel message) envoyé au bot Revente
    demande un point immédiat. Vérifié à chaque passage, donc réponse en une minute environ."""
    rv = cfg.get("telegram_revente") or {}
    token, owner = rv.get("token"), str(rv.get("chat_id", ""))
    if not (token and owner):
        return False
    try:
        ups = base._telegram(token, "getUpdates", {"timeout": 0, "allowed_updates": '["message"]'})["result"]
        if not ups:
            return False
        base._telegram(token, "getUpdates", {"offset": ups[-1]["update_id"] + 1, "timeout": 0})  # marque comme lus
        return any(str((u.get("message") or {}).get("chat", {}).get("id", "")) == owner for u in ups)
    except Exception as e:
        base.log(f"Revente : lecture des messages impossible : {e!r}")
        return False

def rapport_apprentissage(cfg, stats, alertes, dry, force=False):
    """Toutes les heures tant que l'agent apprend : où il en est, recherche par recherche.
    Les noms des recherches ne viennent que des e-mails du moment : rien n'est écrit en clair dans le dépôt."""
    etat = stats.setdefault("apprentissage", {"dernier": 0, "fini": False})
    noms = {h(r.lower()): r for r, _ in alertes}
    lignes, appris = [], 0
    sans_nom = 0
    for cle, prix in sorted(stats["prix"].items(), key=lambda kv: -len(kv[1])):
        n, nom = len(prix), noms.get(cle)
        if nom is None:            # recherche amorcée par l'étude de marché, pas encore d'e-mail
            sans_nom += 1
            appris += n >= MIN_HISTO
            continue
        if n >= MIN_HISTO:
            appris += 1
            q = statistics.quantiles(prix, n=4) if n >= 4 else [min(prix), 0, max(prix)]
            lignes.append(f"✅ {nom} : ~{statistics.median(prix):.0f} € (la moitié entre {q[0]:.0f} et {q[2]:.0f} €), "
                          f"{n} annonces → alerte sous {SEUIL * statistics.median(prix):.0f} €")
        else:
            lignes.append(f"⏳ {nom} : {n}/{MIN_HISTO} annonces")
    total = len(stats["prix"])
    amorcees = stats.get("amorcees", {})
    reelles = sum(1 for k in amorcees if len(stats["prix"].get(k, [])) > 9)   # au moins une vraie annonce
    # fini : tout est appris ET au moins la moitié des recherches amorcées ont reçu de vraies annonces
    fini = total > 0 and appris == total and reelles * 2 >= len(amorcees)
    if not force and fini and etat["fini"]:
        return
    if not force and not fini and time.time() - etat["dernier"] < RAPPORT_TOUTES:
        return
    if total == 0:
        texte = ("📚 Apprentissage du marché : aucun e-mail d'alerte Leboncoin reçu pour l'instant. "
                 "Les premières annonces arrivent en général dans les heures qui suivent la création des recherches.")
    else:
        tete = (f"📊 Point sur le marché ({time.strftime('%H:%M')}) : {total} recherches suivies, toutes apprises."
                if fini and etat["fini"] else
                "🎓 Apprentissage terminé : je connais le prix habituel de toutes tes recherches. "
                "Désormais je ne t'écris plus que pour les vraies bonnes affaires, vérifiées chaque minute."
                if fini else f"📚 Apprentissage du marché : {appris}/{total} recherches ont un prix de référence, "
                f"{reelles}/{len(amorcees)} recherches amorcées ont déjà reçu de vraies annonces parisiennes."
                " Les alertes bonnes affaires sont déjà actives.")
        if sans_nom:
            lignes.append(f"➕ {sans_nom} autre(s) recherche(s) : prix de départ issus de l'étude de marché, "
                          "en attente de leurs premières annonces")
        texte = "\n".join([tete, ""] + lignes)
    if dry or not base.telegram_ok(cfg, "revente"):
        print(texte)
    else:
        try:
            rv = cfg["telegram_revente"] if (cfg.get("telegram_revente") or {}).get("token") else cfg["telegram"]
            base._telegram(rv["token"], "sendMessage", {"chat_id": rv["chat_id"], "text": texte,
                                                        "disable_web_page_preview": "true", "reply_markup": CLAVIER})
        except Exception as e:
            base.log(f"Leboncoin : point d'étape non envoyé : {e!r}")
            return
    etat["dernier"], etat["fini"] = time.time(), fini

def annonce_unique(cfg, stats, dry):
    """annonce.txt : message ponctuel (ex. résultats d'une étude de marché) envoyé une seule fois au bot Revente."""
    f = base.BASE / "annonce.txt"
    if not f.exists():
        return
    texte = f.read_text(encoding="utf-8").strip()
    cle = h(texte)
    if not texte or cle in stats.setdefault("annonces", {}):
        return
    if dry or not base.telegram_ok(cfg, "revente"):
        print(texte)
        return
    try:
        base.send_telegram(cfg, texte, canal="revente")
        stats["annonces"][cle] = time.time()
    except Exception as e:
        base.log(f"Revente : annonce non envoyée : {e!r}")

def main():
    dry = "--dry-run" in sys.argv
    cfg = base.load_config()
    if not (cfg.get("email") or {}).get("password"):
        base.log("Leboncoin : pas d'accès Gmail configuré.")
        return
    force = not dry and demandes_point(cfg)
    stats = base.load_json(STATE, {"vus": {}, "prix": {}})
    # prix de départ de l'étude de marché : alertes possibles dès la première annonce
    for cle, prix in base.load_json(base.BASE / "amorce.json", {}).get("prix", {}).items():
        if len(stats["prix"].get(cle, [])) < MIN_HISTO and not stats.setdefault("amorcees", {}).get(cle):
            stats["prix"][cle] = prix + stats["prix"].get(cle, [])
            stats["amorcees"][cle] = time.time()
    try:
        alertes = lire_alertes(cfg)
    except Exception as e:
        base.log(f"Leboncoin : lecture Gmail impossible : {e!r}")
        return
    nouvelles = 0
    sigs = stats.setdefault("sig", {})
    for rech, ads in alertes:
        cle = h(rech.lower())
        historique = stats["prix"].setdefault(cle, [])
        # historique détaillé [prix, signature] ; les anciens prix (et l'amorce) comptent comme version de base
        hs = sigs.setdefault(cle, [[p, "v=;s=;n=0;p=0"] for p in historique])
        for ad in ads:
            if h(ad["id"]) in stats["vus"]:
                continue
            stats["vus"][h(ad["id"])] = time.time()
            if HORS_SUJET.search(ad["titre"]) or HORS_SUJET.search(comp.norm(ad["titre"])):
                continue
            nouvelles += 1
            mod = comp.modele(ad["titre"])        # modèle exact reconnu dans le titre (iphone 13, lego 75192...)
            sig_m = comp.signature(ad["titre"])   # version complète, pour comparer modèle par modèle
            hm = sigs.setdefault(h("m:" + mod), []) if mod else None
            sig = comp.signature(ad["titre"], rech)
            # 1) annonces du même modèle et de même version ; 2) à défaut, annonces similaires de la
            #    recherche (prix de départ compris), seulement si l'annonce est bien le produit recherché
            ref = comp.reference(sig_m, hm) if hm is not None else None
            if ref is None and (mod is None or mod == comp.modele(rech)):
                ref = comp.reference(sig, hs)
            else:
                sig = sig_m
            vt = comp.prix_vinted(ad["titre"]) or (comp.prix_vinted(rech + " " + ad["titre"]) if mod is None else None)
            historique.append(ad["prix"]); del historique[:-200]
            if mod is None or mod == comp.modele(rech):   # l'historique de la recherche ne garde que son produit
                hs.append([ad["prix"], comp.signature(ad["titre"], rech)]); del hs[:-300]
            if hm is not None:
                hm.append([ad["prix"], sig_m]); del hm[:-300]
            if not ref and not vt:
                continue                         # trop peu d'annonces similaires pour juger
            med = vt["ref"] if vt else ref["mediane"]
            # La référence qui compte : le prix auquel le même produit SE REVEND sur Vinted.
            # Si Vinted est connu, il faut une vraie marge face à lui ; Leboncoin sert en plus de contrôle.
            if vt:
                rv = vt["ref"]                       # un des moins chers en très bon état sur Vinted
                bonne = (rv - ad["prix"] >= MARGE_MIN and ad["prix"] <= 0.80 * rv
                         and ad["prix"] > 0.2 * rv)          # sous 20 % : souvent une arnaque ou une pièce
            else:
                bonne = (ad["prix"] <= SEUIL * med and med - ad["prix"] >= MARGE_MIN
                         and ad["prix"] > 0.2 * med
                         and ad["prix"] <= ref["p10"])    # parmi les 10 % les moins chers des similaires
            if not bonne:
                continue
            msg = message(rech, ad, ref, sig, mod, vt)
            if dry or not base.telegram_ok(cfg, "revente"):
                print(msg, "\n")
                continue
            try:
                base.send_telegram(cfg, msg, [("🛒 Ouvrir l'annonce", lien(ad))], canal="revente")
                base.log(f"Leboncoin : bonne affaire signalée ({ad['prix']:.0f} € vs ~{med:.0f} € "
                         + ("sur Vinted)" if vt else f"pour {ref['n']} similaires)"))
            except Exception as e:
                base.log(f"Leboncoin : alerte non envoyée : {e!r}")
    base.log(f"Leboncoin : {len(alertes)} alerte(s) lue(s), {nouvelles} nouvelle(s) annonce(s).")
    etat = stats.get("apprentissage") or {"dernier": 0, "fini": False}
    tout_fini = etat["fini"] and all(len(v) >= MIN_HISTO for v in stats["prix"].values())
    if force or (not tout_fini and time.time() - etat["dernier"] >= RAPPORT_TOUTES):
        try:
            alertes = lire_alertes(cfg, tout=True) + alertes   # noms des recherches pour le point d'étape
        except Exception as e:
            base.log(f"Leboncoin : relecture pour le point d'étape impossible : {e!r}")
    rapport_apprentissage(cfg, stats, alertes, dry, force)
    annonce_unique(cfg, stats, dry)
    if not dry:
        cutoff = time.time() - 30 * 86400
        stats["vus"] = {k: v for k, v in stats["vus"].items() if v > cutoff}
        STATE.write_text(json.dumps(stats, indent=1), encoding="utf-8")

if __name__ == "__main__":
    main()
