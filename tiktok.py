"""
Publication publique automatique sur TikTok @pepites.drop via Zernio (ex-Late), service déjà
validé par TikTok : l'API officielle n'autorise pas une app perso à publier en public.

Actif dès que le secret GitHub ZERNIO_API_KEY existe (compte TikTok connecté dans Zernio).
Garde-fou : ne publie que sur le compte TikTok dont le nom est pepites.drop.
"""
import json
import os
import time
import urllib.request
import uuid

API = "https://api.zernio.com/v2"
COMPTE_ATTENDU = "pepites.drop"


def _req(chemin: str, corps: dict | None = None, methode: str | None = None) -> dict:
    cle = os.environ["ZERNIO_API_KEY"]
    req = urllib.request.Request(API + chemin, method=methode or ("POST" if corps is not None else "GET"),
                                 data=json.dumps(corps).encode() if corps is not None else None,
                                 headers={"Authorization": f"Bearer {cle}", "Content-Type": "application/json",
                                          "Idempotency-Key": str(uuid.uuid4())})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Zernio {e.code} : {e.read().decode('utf-8', 'replace')[:300]}") from None
    except urllib.error.URLError as e:
        if "CERTIFICATE" not in str(e):
            raise
        import subprocess        # Python du Mac sans certificats : on passe par curl
        cmd = ["curl", "-s", "-X", req.get_method(), API + chemin, "-H", f"Authorization: Bearer {cle}",
               "-H", "Content-Type: application/json"] + (["-d", json.dumps(corps)] if corps is not None else [])
        return json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout or "{}")


def actif() -> bool:
    return bool(os.environ.get("ZERNIO_API_KEY"))


def compte() -> str:
    """Identifiant Zernio du compte TikTok @pepites.drop (refuse tout autre compte)."""
    if os.environ.get("ZERNIO_TIKTOK_ACCOUNT_ID"):
        return os.environ["ZERNIO_TIKTOK_ACCOUNT_ID"]
    r = _req("/accounts?platform=tiktok&status=connected")
    comptes = r.get("accounts") or r.get("data") or (r if isinstance(r, list) else [])
    for c in comptes:
        nom = str(c.get("username") or c.get("handle") or c.get("name") or "").lstrip("@").lower()
        if c.get("platform") == "tiktok" and nom == COMPTE_ATTENDU:
            return c.get("_id") or c.get("id") or c.get("accountId")
    raise RuntimeError(f"Compte TikTok @{COMPTE_ATTENDU} introuvable dans Zernio "
                       f"({[(c.get('platform'), c.get('username')) for c in comptes]})")


def envoyer_fichier(chemin: str) -> str:
    """Upload pré-signé Zernio (les liens GitHub redirigent, ce que Zernio n'accepte pas toujours)."""
    up = _req("/media/uploads", {"filename": "reel.mp4", "contentType": "video/mp4"})
    with open(chemin, "rb") as f:
        req = urllib.request.Request(up["uploadUrl"], data=f.read(), method="PUT",
                                     headers={"Content-Type": "video/mp4"})
    with urllib.request.urlopen(req, timeout=300):
        pass
    fin = _req(f"/media/uploads/{up['id']}/complete", {})
    return fin.get("url") or up["url"]


def publier(video: str, legende: str, attendre: float = 300, ia: bool = False) -> str:
    """Publie la vidéo (fichier local ou URL) en public ; renvoie le lien TikTok (ou du profil s'il tarde)."""
    video_url = video if video.startswith("http") else envoyer_fichier(video)
    corps = {"content": legende[:2200], "mediaItems": [{"type": "video", "url": video_url}],
             "platforms": [{"platform": "tiktok", "accountId": compte(),
                            "platformOptions": {"privacyLevel": "PUBLIC_TO_EVERYONE", "allowComment": True,
                                                "allowDuet": True, "allowStitch": True,
                                                "contentPreviewConfirmed": True, "expressConsentGiven": True,
                                                # plans « mains » générés par IA : déclaration exigée par TikTok
                                                "videoMadeWithAi": bool(ia)}}],
             "publishNow": True}
    post = _req("/posts", corps)
    pid = post.get("id") or post.get("_id") or (post.get("post") or {}).get("_id") or (post.get("post") or {}).get("id")
    fin = time.time() + attendre
    while pid and time.time() < fin:
        time.sleep(10)
        p = _req(f"/posts/{pid}")
        p = p.get("post") or p
        tk = next((x for x in p.get("platforms", []) if x.get("platform") == "tiktok"), {})
        if tk.get("status") == "published":
            return tk.get("platformPostUrl") or f"https://www.tiktok.com/@{COMPTE_ATTENDU}"
        if tk.get("status") == "failed":
            raise RuntimeError(f"TikTok a refusé : {tk.get('error') or tk}")
    return f"https://www.tiktok.com/@{COMPTE_ATTENDU}"


def _nombre(d: dict, *cles) -> int:
    for k in cles:
        for src in (d, d.get("metrics") or {}, d.get("analytics") or {}):
            v = src.get(k) if isinstance(src, dict) else None
            if isinstance(v, (int, float)):
                return int(v)
    return 0


def stats() -> dict:
    """Vues et likes de chaque vidéo publiée, par lien (TikTok synchronise ~ toutes les 90 min)."""
    out = {}
    for d in _req(f"/metrics/posts?accountId={compte()}").get("data") or []:
        lien = (d.get("platformPostUrl") or d.get("url") or d.get("permalink")
                or next((p.get("platformPostUrl") for p in d.get("platforms") or [] if p.get("platformPostUrl")), ""))
        out[lien or str(d.get("postId") or d.get("_id") or d.get("id"))] = {
            "vues": _nombre(d, "views", "video_views", "plays"), "likes": _nombre(d, "likes"),
            "partages": _nombre(d, "shares"), "commentaires": _nombre(d, "comments")}
    return out


def setup():
    """python3 tiktok.py --setup : lit la clé Zernio (sk_…) dans le presse-papiers, vérifie le compte
    @pepites.drop, puis l'enregistre en secret GitHub. La clé n'est jamais affichée."""
    import re
    import subprocess
    cle = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout.strip()
    if not re.fullmatch(r"sk_[A-Za-z0-9]{20,}", cle):
        raise SystemExit("Copie d'abord ta clé API Zernio (elle commence par sk_), puis relance.")
    os.environ["ZERNIO_API_KEY"] = cle
    print("Compte TikTok trouvé :", compte())
    subprocess.run(["gh", "secret", "set", "ZERNIO_API_KEY"], input=cle, text=True, check=True)
    print("✅ Clé enregistrée : les prochains Reels partiront aussi sur TikTok.")


if __name__ == "__main__":
    import sys
    if "--setup" in sys.argv:
        setup()
