"""
Messages privés Instagram @pepites.drop (via Zernio, une fois Instagram relié dans Zernio) :
  • réponse automatique au premier message d'une personne (une fois par 24 h et par conversation) :
    « pas de souci, on passe par Vinted » ;
  • chaque nouveau message est relayé sur le bot Pépites, pour que tu finalises la vente sur Vinted.

Garde-fou : uniquement le compte Instagram dont le nom est pepites.drop (jamais un autre compte).
Rien n'est stocké d'autre que les identifiants techniques des messages déjà vus (pas le contenu).
"""
import time

import tiktok                                  # client Zernio (même clé API)

COMPTE_ATTENDU = "pepites.drop"
REPONSE = ("Coucou ! Pas de souci 😊 Pour commander, on passe par Vinted : c'est simple, ton paiement est protégé "
           "et la livraison est suivie. Je t'envoie le lien de l'annonce ici très vite !")


def compte_instagram() -> str | None:
    r = tiktok._req("/accounts?platform=instagram&status=connected")
    comptes = r.get("accounts") or r.get("data") or (r if isinstance(r, list) else [])
    for c in comptes:
        nom = str(c.get("username") or c.get("handle") or c.get("name") or "").lstrip("@").lower()
        if c.get("platform") == "instagram" and nom == COMPTE_ATTENDU:
            return c.get("_id") or c.get("id") or c.get("accountId")
    return None


def relever(etat: dict, envoyer, log=print, dry=False):
    """Appelé régulièrement par l'agent Pépites. envoyer(texte) poste sur le bot Telegram."""
    if not tiktok.actif():
        return
    if time.time() - etat.get("dm_compte_t", 0) > 3600:           # on revérifie le compte toutes les heures
        etat["dm_compte"] = compte_instagram()
        etat["dm_compte_t"] = time.time()
    compte = etat.get("dm_compte")
    if not compte:
        return
    vus = etat.setdefault("dm_vus", {})                           # id message -> date (purgé après 14 j)
    repondus = etat.setdefault("dm_repondus", {})                 # id conversation -> date de la réponse auto
    premier_passage = not vus and not etat.get("dm_init")
    r = tiktok._req(f"/conversations?accountId={compte}&platform=instagram&limit=30&sort=last-message-desc")
    for conv in r.get("data") or []:
        cid = conv.get("id")
        if not cid:
            continue
        msgs = tiktok._req(f"/conversations/{cid}/messages?accountId={compte}&limit=10&sort=sent-desc").get("data") or []
        nouveaux = [m for m in msgs if m.get("direction") == "incoming" and m.get("id") and m["id"] not in vus]
        for m in nouveaux:
            vus[m["id"]] = time.time()
        if not nouveaux or premier_passage:                       # l'historique déjà là n'est pas relayé
            continue
        qui = conv.get("participantUsername") or conv.get("participantName") or "quelqu'un"
        texte = " / ".join((m.get("message") or "[pièce jointe]") for m in reversed(nouveaux))[:600]
        # tu as écrit toi-même dans cette conversation (le -10 % après un commentaire) : pas de réponse auto
        a_toi = any(m.get("direction") == "outgoing" and (m.get("message") or "") != REPONSE for m in msgs)
        auto = time.time() - repondus.get(cid, 0) > 86400 and not a_toi
        if auto and not dry:
            try:
                tiktok._req("/messages", {"conversationId": cid, "message": REPONSE})
                repondus[cid] = time.time()
            except Exception as e:
                log(f"DM : réponse automatique impossible : {e!r}")
                auto = False
        envoyer(f"💬 DM Instagram de @{qui} :\n« {texte} »\n"
                + ("🤖 Réponse auto envoyée : « pas de souci, on passe par Vinted ».\n" if auto else "")
                + "👉 Réponds-lui dans l'appli Instagram avec le lien de ton annonce Vinted.")
    etat["dm_init"] = True
    limite = time.time() - 14 * 86400
    for d in (vus, repondus):
        for k in [k for k, t in d.items() if t < limite]:
            del d[k]
