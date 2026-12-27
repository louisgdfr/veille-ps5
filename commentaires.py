#!/usr/bin/env python3
"""
Commentaires des Reels @pepites.drop -> bot Pépites, pour que tu envoies le -10 % en DM.

Le Reel dit « Commente « LAMPE » et je t'envoie -10 % en DM » : chaque nouveau commentaire t'arrive
sur Telegram avec le pseudo, le texte et un bouton qui ouvre directement la conversation Instagram.
  • Instagram : API Graph (jeton du compte pepites.drop déjà utilisé pour publier) ;
  • TikTok : via Zernio (si le compte TikTok est relié en mode Business), sinon ignoré sans bruit.
Rien n'est publié ni envoyé aux personnes : tu gardes la main sur les DM.
"""
import json
import time
import urllib.parse
import urllib.request

COMPTE = "pepites.drop"


def _get(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "pepites/1.0"}), timeout=30) as r:
        return json.loads(r.read().decode())


def instagram() -> list[dict]:
    import instagram as ig
    token, uid = ig.config()
    if not (token and uid):
        return []
    g = ig._graph(token)
    moi = _get(f"{g}/{uid}?fields=username&access_token={token}")
    if moi.get("username") != COMPTE:                         # garde-fou : uniquement pepites.drop
        raise RuntimeError(f"compte inattendu : {moi.get('username')}")
    medias = _get(f"{g}/{uid}/media?fields=id,permalink,caption,comments_count&limit=15&access_token={token}").get("data", [])
    out = []
    for m in medias:
        if not m.get("comments_count"):
            continue
        cs = _get(f"{g}/{m['id']}/comments?fields=id,text,username,timestamp&limit=50&access_token={token}").get("data", [])
        for c in cs:
            if c.get("username") == COMPTE:
                continue
            out.append({"id": "ig:" + c["id"], "plateforme": "Instagram", "qui": c.get("username") or "?",
                        "texte": c.get("text") or "", "post": m.get("permalink"),
                        "titre": (m.get("caption") or "").split("\n")[1:2] or [""],
                        "dm": f"https://ig.me/m/{c.get('username')}" if c.get("username") else None})
    return out


def tiktok() -> list[dict]:
    import tiktok as tk
    if not tk.actif():
        return []
    acc = tk.compte()
    posts = tk._req(f"/posts?platform=tiktok&status=published&limit=15").get("data", [])
    out = []
    for p in posts:
        for leg in p.get("platforms", []):
            if leg.get("platform") != "tiktok" or not leg.get("platformPostId"):
                continue
            q = urllib.parse.urlencode({"accountId": leg.get("accountId") or acc, "postId": leg["platformPostId"], "limit": 50})
            for c in tk._req(f"/comments?{q}").get("data", []):
                f = c.get("from") or {}
                if f.get("isOwner"):
                    continue
                out.append({"id": "tt:" + str(c.get("id")), "plateforme": "TikTok", "qui": f.get("username") or f.get("name") or "?",
                            "texte": c.get("message") or "", "post": leg.get("platformPostUrl"),
                            "titre": [(p.get("content") or "").split("\n")[1] if "\n" in (p.get("content") or "") else ""],
                            "dm": f"https://www.tiktok.com/@{f['username']}" if f.get("username") else None})
    return out


def relever(etat: dict, envoyer, log=print, dry=False):
    """Toutes les ~5 min (appelé par l'écoute Pépites). Premier passage : on mémorise sans rien envoyer."""
    vus = etat.setdefault("com_vus", {})
    premier = not etat.get("com_init")
    for nom, f in (("Instagram", instagram), ("TikTok", tiktok)):
        if time.time() < etat.get(f"com_pause_{nom}", 0):
            continue
        try:
            coms = f()
        except Exception as e:
            log(f"Commentaires {nom} illisibles : {e!r}"[:300])
            etat[f"com_pause_{nom}"] = time.time() + 3600         # droits manquants, etc. : on réessaie dans 1 h
            continue
        for c in coms:
            if c["id"] in vus:
                continue
            vus[c["id"]] = time.time()
            if premier:
                continue
            titre = (c["titre"] or [""])[0][:60]
            texte = (f"💬 {c['plateforme']} · @{c['qui']} a commenté{(' « ' + titre + ' »') if titre else ''} :\n"
                     f"« {c['texte'][:300]} »\n→ envoie-lui le -10 % en DM")
            boutons = [[b for b in ([{"text": "✉️ Lui écrire", "url": c["dm"]}] if c.get("dm") else []) +
                        ([{"text": "👀 Le post", "url": c["post"]}] if c.get("post") else [])]]
            if not dry:
                envoyer(texte, [b for b in boutons if b])
            else:
                print(texte)
    etat["com_init"] = True
    for k in [k for k, t in vus.items() if time.time() - t > 30 * 86400]:
        del vus[k]


if __name__ == "__main__":                   # diagnostic : uniquement des nombres (journaux publics)
    for nom, f in (("Instagram", instagram), ("TikTok", tiktok)):
        try:
            print(nom, ":", len(f()), "commentaire(s) lisible(s)")
        except Exception as e:
            print(nom, ": illisible :", str(e)[:160])
