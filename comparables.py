"""
Comparaison avec des annonces vraiment similaires.

Une annonce moins chère que la moyenne de la recherche n'est pas forcément une affaire :
un iPhone 13 64 Go est normalement moins cher qu'un 256 Go, une PS5 digitale moins chère
qu'une PS5 avec lecteur, une console seule moins chère qu'un pack avec 3 jeux.
On résume donc chaque titre en une « signature » (version, stockage, neuf ou occasion, seule
ou en pack) et on ne compare une annonce qu'aux annonces de même signature.
"""
import re
import statistics
import unicodedata

# Mots qui changent la valeur d'un produit (ignorés s'ils font partie de la recherche elle-même)
VARIANTES = {
    "pro": "pro", "max": "max", "mini": "mini", "plus": "plus", "ultra": "ultra", "lite": "lite",
    "oled": "oled", "slim": "slim", "xl": "xl", "fe": "fe", "air": "air",
    "digital": "digital", "digitale": "digital", "numerique": "digital",
}
NEUF = re.compile(r"\b(neufs?|neuves?|scellee?s?|blister|jamais (servie?s?|utilisee?s?|ouverte?s?)|sous emballage)\b")
PACK = re.compile(r"(\+|\bpack\b|\blot\b|\bbundle\b|\b\d+ jeux\b|\bavec (\w+ ){0,2}(jeux?|manettes?)\b|\b2 manettes\b)")
STOCKAGE = re.compile(r"\b(\d+(?:[.,]\d)?)\s?(go|gb|to|tb)\b")
MIN_SIMILAIRES = 5


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+]+", " ", s)).strip()


def signature(titre: str, recherche: str = "") -> str:
    """Ex. « iPhone 13 Pro 256 Go neuf » pour la recherche « iphone 13 » -> "v=pro;s=256;n=1;p=0"."""
    t, q = norm(titre), set(norm(recherche).split())
    v = sorted({VARIANTES[w] for w in t.split() if w in VARIANTES and w not in q and VARIANTES[w] not in q})
    tailles = []
    for nb, unite in STOCKAGE.findall(t):
        go = float(nb.replace(",", ".")) * (1000 if unite in ("to", "tb") else 1)
        if go >= 16:                       # en dessous : sans doute de la RAM
            tailles.append(int(go))
    s = str(max(tailles)) if tailles else ""
    n = "1" if NEUF.search(t) else "0"
    p = "1" if PACK.search(t) else "0"
    return f"v={','.join(v)};s={s};n={n};p={p}"


def _parts(sig: str) -> dict:
    return dict(x.split("=", 1) for x in (sig or "v=;s=;n=0;p=0").split(";"))


def compatibles(a: str, b: str) -> bool:
    """Même version, même état (neuf/occasion), même contenu (seule/pack) ; stockage identique
    ou inconnu d'un côté. Les prix de départ de l'étude de marché ont la signature de base."""
    x, y = _parts(a), _parts(b)
    if (x["v"], x["n"], x["p"]) != (y["v"], y["n"], y["p"]):
        return False
    return not x["s"] or not y["s"] or x["s"] == y["s"]


def reference(sig: str, historique: list) -> dict | None:
    """historique : [[prix, signature], ...]. Renvoie le prix de référence des annonces similaires,
    ou None s'il y en a trop peu pour juger (mieux vaut ne rien dire qu'une fausse bonne affaire)."""
    sim = sorted(p for p, s in historique if compatibles(sig, s))
    if len(sim) < MIN_SIMILAIRES:
        return None
    q = statistics.quantiles(sim, n=10) if len(sim) >= 10 else None
    return {"mediane": statistics.median(sim), "n": len(sim),
            "p10": q[0] if q else sim[0], "moins_cheres": sim[:3]}


def decrire(sig: str) -> str:
    """Texte lisible de la signature, pour le message Telegram."""
    x = _parts(sig)
    bouts = []
    if x["v"]:
        bouts.append("version " + " ".join(x["v"].split(",")))
    if x["s"]:
        bouts.append(f"{x['s']} Go" if int(x["s"]) < 1000 else f"{int(x['s']) // 1000} To")
    bouts.append("neuf" if x["n"] == "1" else "occasion")
    bouts.append("en pack" if x["p"] == "1" else "seul")
    return ", ".join(bouts)
