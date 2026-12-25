#!/usr/bin/env python3
"""
Agent Pépites : te soumet 3 fois par jour (10 h, 13 h, 19 h) un objet qui peut devenir viral,
sur le bot Telegram Revente, avec deux boutons ✅ / ❌.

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
CRENEAUX = (10, 13, 19)
DELAI_PHOTOS = 3 * 3600
HASHTAGS = {
    "deco": "#decochambre #roomdecor #pepite #trouvaille #tiktokmademebuyit",
    "tech": "#gadget #techtok #pepite #trouvaille #tiktokmademebuyit",
    "cuisine": "#cuisine #gadgetcuisine #pepite #trouvaille #tiktokmademebuyit",
    "beaute": "#beaute #skincare #pepite #trouvaille #tiktokmademebuyit",
    "": "#pepite #trouvaille #bonplan #tiktokmademebuyit #idéecadeau",
}


def _id(q: str) -> str:
    return hashlib.sha256(q.encode()).hexdigest()[:8]


def prix_psycho(x: float) -> str:
    """24.3 -> « 24,90 € » ; 9 -> « 9,90 € »."""
    p = max(4.9, round(x) - 0.1)
    return f"{p:.2f} €".replace(".", ",")


def _bot(cfg):
    rv = cfg.get("telegram_revente") or {}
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


def envoyer_video(cfg, chemin: str, legende: str):
    token, chat = _bot(cfg)
    limite = "----" + uuid.uuid4().hex
    corps = bytearray()
    for k, v in (("chat_id", chat), ("caption", legende[:1000]), ("supports_streaming", "true")):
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
        amazon = "https://www.amazon.fr/s?k=" + urllib.parse.quote(c.get("recherche_amazon") or c["q"])
        texte = "\n".join(x for x in [
            f"💎 Pépite à valider ({len(etat['produits'])})",
            f"{c.get('nom') or c['q'].capitalize()}",
            f"🛒 Achat ~{achat:.0f} € · prix conseillé {prix}" + (f" (×{float(prix.split()[0].replace(',', '.')) / achat:.1f})" if achat else ""),
            f"🔥 Pourquoi : {c.get('pourquoi', '')}",
            f"🎬 Idée de Reel : {c.get('idee_reel', '')}" if c.get("idee_reel") else "",
            f"⭐ Potentiel : {c.get('score', '?')}/10",
            "Réponds avec les boutons, ou « prix 24,90 » pour changer le prix.",
        ] if x)
        envoyer(cfg, texte, [[{"text": "✅ Oui", "callback_data": f"pp:oui:{pid}"},
                              {"text": "❌ Non", "callback_data": f"pp:non:{pid}"}],
                             [{"text": "🔎 Voir sur Amazon", "url": amazon}]], dry)
        return pid
    return None


def fabriquer_reel(cfg, p: dict, dry: bool):
    c = p["c"]
    nom = c.get("nom") or c["q"].capitalize()
    accroche = c.get("accroche") or "Le gadget que personne ne connaît encore"
    atouts = c.get("atouts") or [c.get("pourquoi", "")[:60]]
    with tempfile.TemporaryDirectory() as d:
        photos = [x for x in (telecharger_photo(cfg, f, Path(d)) for f in p["photos"][:3]) if x] if not dry else []
        sortie = str(Path(d) / "reel.mp4")
        subprocess.run([sys.executable, str(base.BASE / "reel.py"), sortie, nom, accroche, "|".join(atouts),
                        p["prix"], *photos], check=True)
        cat = next((k for k in HASHTAGS if k and k in (c.get("categorie") or "")), "")
        legende = (f"{accroche} 👀\n{nom} — {p['prix']}\n💌 Écris « PÉPITE » en DM · envoi partout en France\n"
                   f"{HASHTAGS[cat]}")
        if dry:
            print("Reel :", sortie, "\n", legende)
            return
        envoyer_video(cfg, sortie, "🎬 Ton Reel est prêt. Ajoute un son tendance dans Instagram avant de publier.")
    prompt = (f"Vertical 9:16 UGC-style product video, 8 seconds. Close-up of a person's hands unboxing and using "
              f"a {c.get('nom_en') or c['q']} on a bedroom desk, natural window light, handheld phone camera, "
              f"slight motion, realistic skin and fingers, no text, no logo.")
    envoyer(cfg, "📝 Légende à copier :\n\n" + legende +
            "\n\n🤖 Prompt pour un générateur vidéo IA (crédits gratuits Kling, Veo…) :\n" + prompt +
            "\n\n⚠️ Si tu utilises une vidéo IA réaliste, active l'étiquette « Info sur l'IA » d'Instagram.")


def traiter_boite(cfg, etat, dry):
    items = boite.prendre(cfg, lambda i: (i["type"] == "bouton" and i["data"].startswith("pp:")) or
                          i["type"] == "photo" or (i["type"] == "texte" and re.match(
                              r"^(go|prix\s*[\d.,]+|oui|non)\b", i["texte"].lower())))
    actifs = sorted(((k, v) for k, v in etat["produits"].items() if v["statut"] in ("attente", "photos")),
                    key=lambda kv: -kv[1]["t"])
    for it in items:
        if it["type"] == "bouton":
            _, choix, pid = it["data"].split(":")
            p = etat["produits"].get(pid)
            if not p:
                continue
            if choix == "non":
                p["statut"] = "non"
                envoyer(cfg, f"❌ « {p['q']} » écarté.", dry=dry)
            else:
                p.update(statut="photos", t_oui=time.time())
                envoyer(cfg, f"✅ « {p['q']} » validé à {p['prix']}.\n📸 Envoie-moi 1 à 3 captures du produit "
                             f"(depuis Amazon), puis écris « go ». Sans photo, je fais un Reel en texte animé "
                             f"dans 3 h, ou tout de suite si tu écris « go ».", dry=dry)
        elif it["type"] == "photo":
            cible = next((v for k, v in actifs if v["statut"] == "photos"), None)
            if cible:
                cible["photos"].append(it["file_id"])
                if len(cible["photos"]) >= 3:
                    cible["go"] = True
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
        if p["statut"] == "photos" and (p.get("go") or time.time() - p.get("t_oui", 0) > DELAI_PHOTOS):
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
    traiter_boite(cfg, etat, dry)
    jour, heure = datetime.now().strftime("%Y-%m-%d"), datetime.now().hour
    if etat["jour"] != jour:
        etat.update(jour=jour, creneaux=[])
    du = [h for h in CRENEAUX if h <= heure and h not in etat["creneaux"]]
    if du or "--soumettre" in sys.argv:
        pid = soumettre(cfg, etat, cands, dry)
        etat["creneaux"] += du          # créneaux manqués : un seul envoi
        if pid:
            base.log(f"Pépites : « {etat['produits'][pid]['q']} » soumis.")
    if not dry:
        ETAT.write_text(json.dumps(etat, ensure_ascii=False, indent=0))
        boite.purger()


if __name__ == "__main__":
    main()
