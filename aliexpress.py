"""
Photos et prix d'achat réels d'un produit, depuis AliExpress (pages publiques autorisées par
son robots.txt : la recherche /w/wholesale-*.html et les fiches /item/<id>.html).

  trouver("lampe sablier projection") -> {"id", "titre", "prix", "vendus", "url", "images": [...]} ou None
"""
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
BASE = "https://fr.aliexpress.com"
COOKIE = "aep_usuc_f=site=fra&c_tp=EUR&region=FR&b_locale=fr_FR; intl_locale=fr_FR; xman_us_f=x_locale=fr_FR&x_l=0"   # site français, en euros
VIDE = {"de", "du", "des", "la", "le", "les", "pour", "avec", "et", "en", "a", "au", "aux", "un", "une"}


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9", "Cookie": COOKIE})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        if "CERTIFICATE" not in str(e):
            raise
        import subprocess        # Python du Mac sans certificats
        return subprocess.run(["curl", "-s", "-m", "30", "-A", UA, "-H", "Accept-Language: fr-FR", "-b", COOKIE, url],
                              capture_output=True, text=True, check=True).stdout


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"[^a-z0-9 ]", " ", "".join(c for c in s if not unicodedata.combining(c)))


GENERIQUES = {"lampe", "led", "light", "mini", "projection", "projecteur", "lumiere", "lumineux", "lumineuse",
              "veilleuse", "porte", "cle", "cles", "sac", "deco", "decoration", "maison", "chambre", "cadeau",
              "enfant", "usb", "rechargeable", "tactile", "couleur", "couleurs", "table", "nuit", "bureau",
              "original", "originale", "personnalise", "accessoire", "objet", "gadget", "kit", "set", "lot"}


def _racine(m: str) -> str:
    return m[:-1] if len(m) > 4 and m[-1] in "sx" else m


def _mots(s: str) -> set:
    return {_racine(m) for m in _norm(s).split() if len(m) > 2 and m not in VIDE}


def _distinctifs(q: str) -> set:
    return {m for m in _mots(q) if m not in {_racine(g) for g in GENERIQUES}}


def _tableau(h: str, cle: str) -> list:
    """Extrait le tableau JSON qui suit `"cle":` (comptage des crochets, chaînes comprises)."""
    i = h.find(f'"{cle}"')
    if i < 0:
        return []
    i = h.find("[", i)
    prof, dans, esc = 0, False, False
    for j in range(i, min(len(h), i + 2_000_000)):
        c = h[j]
        if dans:
            esc = (c == "\\") and not esc
            if c == '"' and not esc:
                dans = False
            continue
        if c == '"':
            dans = True
        elif c == "[":
            prof += 1
        elif c == "]":
            prof -= 1
            if prof == 0:
                try:
                    return json.loads(h[i:j + 1])
                except Exception:
                    return []
    return []


def _vendus(t: str) -> int:
    t = (t or "").lower().replace(" ", "").replace("+", "")
    m = re.search(r"([\d.,]+)(k)?", t)
    if not m:
        return 0
    n = float(m.group(1).replace(",", "."))
    return int(n * 1000) if m.group(2) else int(n)


def chercher(q: str) -> list[dict]:
    slug = re.sub(r"\s+", "-", _norm(q).strip())
    h = _get(f"{BASE}/w/wholesale-{urllib.parse.quote(slug)}.html")
    m = re.search(r'"itemList":\{"content":', h)
    items = _tableau(h[m.start():], "content") if m else []
    out = []
    for it in items:
        try:
            titre = (it.get("title") or {}).get("displayTitle") or ""
            img = (it.get("image") or {}).get("imgUrl") or ""
            prix = ((it.get("prices") or {}).get("salePrice") or {}).get("minPrice")
            if not (it.get("productId") and titre and img and prix):
                continue
            out.append({"id": str(it["productId"]), "titre": titre, "prix": float(prix),
                        "image": ("https:" + img) if img.startswith("//") else img,
                        "vendus": _vendus((it.get("trade") or {}).get("tradeDesc", "")),
                        "url": f"{BASE}/item/{it['productId']}.html"})
        except Exception:
            continue
    return out


def images_fiche(pid: str) -> list[str]:
    h = _get(f"{BASE}/item/{pid}.html")
    m = re.search(r'"imagePathList":(\[[^\]]*\])', h)
    try:
        imgs = [u for u in json.loads(m.group(1)) if u.startswith("http")] if m else []
    except Exception:
        imgs = []
    if not imgs:                                   # autre mise en page : image de partage de la fiche
        imgs = re.findall(r'<meta[^>]+property="og:image"[^>]+content="(https://[^"]+)"', h)[:1]
    return imgs


EXCLUS = re.compile(r"\b(kit|diy|bricolage|pcb|module|carte|piece|pieces|remplacement|rechange|moule|"
                    r"autocollant|sticker|housse|etui|support|batterie|cable|chargeur|ampoule|accessoires?)\b")


def trouver(q: str, prix_max: float = 60, prix_attendu: float | None = None, images: bool = True, strict: bool = False) -> dict | None:
    """Le produit qui correspond le mieux à q : tous les mots distinctifs (ex. « sablier »), aucun mot
    d'accessoire ou de kit, prix cohérent, en respectant l'ordre de pertinence d'AliExpress."""
    cible, cles = _mots(q), _distinctifs(q)
    if not cible:
        return None
    res = chercher(q)
    if not res and strict:
        raise RuntimeError("AliExpress n'a renvoyé aucun résultat (limite de requêtes ?)")
    notes = []
    for rang, r in enumerate(res):
        t = _mots(r["titre"])
        commun = len(cible & t) / len(cible)
        if not cles <= t or commun < 0.5 or EXCLUS.search(_norm(r["titre"])) or r["prix"] > prix_max:
            continue
        if prix_attendu and not prix_attendu / 3 <= r["prix"] <= prix_attendu * 4:
            continue
        import math
        notes.append((commun * 4 - rang * 0.12 + math.log10(1 + r["vendus"]) * 0.6, r))
    for _, r in sorted(notes, key=lambda x: -x[0])[:1]:
        if not images:
            return r
        time.sleep(1.5)
        try:
            imgs = images_fiche(r["id"])
        except Exception:
            imgs = []
        r["images"] = (imgs or [r["image"]])[:6]
        return r
    return None


if __name__ == "__main__":
    import sys
    print(json.dumps(trouver(" ".join(sys.argv[1:]) or "lampe sablier projection"), ensure_ascii=False, indent=1))
