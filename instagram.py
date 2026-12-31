#!/usr/bin/env python3
"""
Publication automatique d'un Reel sur @pepites.drop (API Instagram officielle, connexion unifiée).

Secrets GitHub : IG_TOKEN (jeton du compte pepites.drop), IG_USER_ID.
Le jeton (60 jours) est renouvelé automatiquement chaque semaine. Le jeton renouvelé est gardé
CHIFFRÉ dans ig_token.enc (AES-256, clé dans le secret IG_CLE) : le dépôt public ne contient
jamais le jeton en clair.

  python3 instagram.py --setup --presse-papiers   (sur le Mac : enregistre le jeton copié)
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

GRAPH_IG = "https://graph.instagram.com/v23.0"
GRAPH_FB = "https://graph.facebook.com/v23.0"   # jetons système « EAA… » (connexion unifiée, sans expiration)


def _graph(token: str) -> str:
    return GRAPH_FB if token.startswith("EAA") else GRAPH_IG
COMPTE_ATTENDU = "pepites.drop"


def _req(url: str, data: dict | None = None) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Instagram {e.code} : {e.read().decode('utf-8', 'replace')[:300]}") from None
    except urllib.error.URLError as e:
        if "CERTIFICATE" not in str(e):
            raise
        # Python du Mac sans certificats : curl utilise ceux du système
        cmd = ["curl", "-s", "--max-time", "60", url]
        for k, v in (data or {}).items():
            cmd[1:1] = ["--data-urlencode", f"{k}={v}"]
        return json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)


ENC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ig_token.enc")
DATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ig_token_date.txt")


def _openssl(args: list, entree: str) -> str:
    return subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-a", "-A", *args, "-pass", "env:IG_CLE"],
                          input=entree, capture_output=True, text=True, check=True).stdout.strip()


def config() -> tuple[str | None, str | None]:
    token = None
    if os.environ.get("IG_CLE") and os.path.exists(ENC):
        try:
            token = _openssl(["-d"], open(ENC).read().strip() + "\n")
        except Exception:
            token = None
    return token or os.environ.get("IG_TOKEN"), os.environ.get("IG_USER_ID")


def entretien_jeton(log=print):
    """Une fois par semaine : prolonge le jeton et le range chiffré dans le dépôt."""
    token, _ = config()
    if not (token and os.environ.get("IG_CLE")) or token.startswith("EAA"):   # jeton système : n'expire pas
        return
    dernier = float(open(DATE).read()) if os.path.exists(DATE) else 0
    if time.time() - dernier < 7 * 86400:
        return
    try:
        neuf = renouveler(token)
        open(ENC, "w").write(_openssl([], neuf) + "\n")
        open(DATE, "w").write(str(time.time()))
        log("Instagram : jeton prolongé de 60 jours.")
    except Exception as e:
        log(f"Instagram : renouvellement du jeton impossible : {e!r}")


def publier_reel(video_url: str, legende: str) -> str:
    """Crée le conteneur Reel, attend qu'Instagram ait traité la vidéo, publie. Renvoie le lien du Reel."""
    token, uid = config()
    if not (token and uid):
        raise RuntimeError("IG_TOKEN / IG_USER_ID absents")
    GRAPH = _graph(token)
    moi = _req(f"{GRAPH}/{uid}?fields=username&access_token={token}")
    if moi.get("username") != COMPTE_ATTENDU:        # garde-fou : jamais un autre compte
        raise RuntimeError(f"Jeton lié à @{moi.get('username')}, pas à @{COMPTE_ATTENDU} : publication annulée")
    c = _req(f"{GRAPH}/{uid}/media", {"media_type": "REELS", "video_url": video_url, "caption": legende[:2200],
                                       "share_to_feed": "true", "access_token": token})["id"]
    for _ in range(40):                               # jusqu'à ~5 min de traitement
        st = _req(f"{GRAPH}/{c}?fields=status_code,status&access_token={token}")
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Traitement vidéo refusé : {st}")
        time.sleep(8)
    else:
        raise RuntimeError("Instagram n'a pas fini de traiter la vidéo à temps")
    mid = _req(f"{GRAPH}/{uid}/media_publish", {"creation_id": c, "access_token": token})["id"]
    try:
        lien = _req(f"{GRAPH}/{mid}?fields=permalink&access_token={token}").get("permalink", "")
    except Exception:
        lien = ""                                     # publié, mais lien illisible : surtout ne pas republier
    return lien


def renouveler(token: str) -> str:
    """Prolonge le jeton de 60 jours (possible dès qu'il a plus de 24 h)."""
    return _req(f"{GRAPH_IG.rsplit('/', 1)[0]}/refresh_access_token?grant_type=ig_refresh_token&access_token={token}")["access_token"]


def setup():
    if "--presse-papiers" not in sys.argv:
        sys.exit("Copie le jeton dans Meta for Developers, puis : python3 instagram.py --setup --presse-papiers")
    token = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout.strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-|.]{40,}", token):
        sys.exit("Le presse-papiers ne contient pas de jeton Instagram : copie-le puis relance.")
    moi = _req(f"{_graph(token)}/me?fields=user_id,username&access_token={token}")
    if moi.get("username") != COMPTE_ATTENDU:
        sys.exit(f"Ce jeton est celui de @{moi.get('username')}, pas de @{COMPTE_ATTENDU} : rien n'est enregistré.")
    try:                                    # jeton longue durée (60 jours) si c'en est un court
        token = renouveler(token)
    except Exception:
        pass
    import secrets as _s
    for nom, val in (("IG_TOKEN", token), ("IG_USER_ID", str(moi.get("user_id") or moi.get("id"))),
                     ("IG_CLE", _s.token_urlsafe(32))):
        subprocess.run(["gh", "secret", "set", nom], input=val, text=True, check=True,
                       cwd=os.path.dirname(os.path.abspath(__file__)))
    print(f"✅ @{moi['username']} connecté : les Reels validés seront publiés automatiquement.")


if __name__ == "__main__":
    if "--setup" in sys.argv:
        setup()
