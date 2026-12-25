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


# --- Reconnaissance du modèle exact -------------------------------------------------
# Une recherche « iphone 13 » ramène aussi des iPhone 12, une recherche « lego star wars » mélange
# des centaines de boîtes. On identifie donc le modèle dans le titre et on compare modèle par modèle.
MODELES = [
    (r"\bdualsense edge\b", "dualsense edge"),
    (r"\bsurface (pro|laptop|go) ?(\d{1,2})?\b", "surface {0} {1}"),
    (r"\bgalaxy (?:z )?(flip|fold) ?(\d)\b", "galaxy z {0} {1}"),
    (r"\bkitchenaid (artisan|classic|heavy duty)\b", "kitchenaid {0}"),
    (r"\bray.?ban (?:x )?meta\b", "ray-ban meta"),
    (r"\bcanon (?:eos )?(m\d{1,3}|r\d{1,2}|\d{2,4}d)\b", "canon {0}"),
    (r"\bsony (?:alpha )?(a\d{4}|a7 ?(?:r|s|c)? ?(?:i{1,4}|\d)?|zv.?e?\d{1,2})\b", "sony {0}"),
    (r"\bsalomon (xt.?6|xt.?4|speedcross ?\d?|acs pro)\b", "salomon {0}"),
    (r"\bdelonghi (magnifica|dinamica|eletta|rivelia)\b", "delonghi {0}"),
    (r"\b(?:trottinette )?xiaomi (pro ?\d|essential|\d lite|scooter \d)\b", "xiaomi {0}"),
    (r"\bninebot (g\d{2}|max g\d|f\d{2}|e\d{2})\b", "ninebot {0}"),
    (r"\bgarmin (forerunner|fenix|venu|epix|instinct) ?(\d{1,3})\b", "garmin {0} {1}"),
    (r"\bbeats (studio|solo|fit|powerbeats)? ?(pro|buds|\d)\b", "beats {0} {1}"),
    (r"\bapple pencil ?(pro|\d|usb.?c)?\b", "apple pencil {0}"),
    (r"\broborock (s\d{1,2}|q\d{1,2})\b", "roborock {0}"),
    (r"\bsonos (one|era \d{3}|beam|arc|move|roam)\b", "sonos {0}"),
    (r"\bjbl (charge|flip|xtreme|boombox|go) ?(\d)\b", "jbl {0} {1}"),
    (r"\b(?:dji )?osmo (pocket|action) ?(\d)\b", "dji osmo {0} {1}"),
    (r"\bmarshall (stanmore|acton|woburn|emberton|major|monitor) ?(i{1,3}|\d)?\b", "marshall {0} {1}"),
    (r"\byeezy (?:boost )?(350|700|500)\b", "yeezy {0}"),
    (r"\b(?:asics )?(?:gel.?)?kayano ?(\d{2})\b", "asics kayano {0}"),
    (r"\biphone (\d{1,2}|se|x[rs]?)\b", "iphone {0}"),
    (r"\bipad (pro|air|mini)? ?(\d{1,2})?\b", "ipad {0} {1}"),
    (r"\bmacbook (air|pro) (m\d)\b", "macbook {0} {1}"),
    (r"\bimac (m\d)\b", "imac {0}"),
    (r"\bairpods (pro|max)? ?(\d)?\b", "airpods {0} {1}"),
    (r"\bapple watch (?:series |s)?(\d{1,2}|se|ultra ?\d?)\b", "apple watch {0}"),
    (r"\bgalaxy (s\d{2}|z (?:flip|fold) ?\d|a\d{2}|tab s\d)\b", "galaxy {0}"),
    (r"\bpixel (\d{1,2}a?)\b", "pixel {0}"),
    (r"\b(ps5|ps4|ps3|ps vita|psp)\b", "{0}"),
    (r"\bplaystation (5|4|portal|vr ?2)\b", "playstation {0}"),
    (r"\bxbox (series [xs]|one [xs]?|360)\b", "xbox {0}"),
    (r"\b(?:nintendo )?switch ?(2|oled|lite)?\b", "switch {0}"),
    (r"\b(new )?(2|3)ds( xl)?\b", "{0}{1}ds{2}"),
    (r"\bgame ?boy (advance sp|advance|color|pocket)?\b", "game boy {0}"),
    (r"\b(gamecube|wii u|wii|steam deck|rog ally|legion go)\b", "{0}"),
    (r"\bmeta quest (\d)\b|\boculus quest (\d)\b", "quest {0}{1}"),
    (r"\b(rtx|gtx|rx) ?(\d{3,4})( ti| super| xt)?\b", "{0} {1}{2}"),
    (r"\bdyson (v\d{1,2}|airwrap|supersonic|gen5)\b", "dyson {0}"),
    (r"\bgopro (?:hero ?)?(\d{1,2})\b", "gopro {0}"),
    (r"\bdji (mini \d|air \d|avata ?\d?)\b", "dji {0}"),
    (r"\b(?:sony )?wh ?1000 ?xm(\d)\b|\bsony xm(\d)\b", "sony xm{0}{1}"),
    (r"\bbose (qc ?\d{2}|quietcomfort ?(?:\d{2}|ultra)?)\b", "bose {0}"),
    (r"\blego\b.*?\b(\d{4,6})\b", "lego {0}"),          # numéro de boîte LEGO : identification exacte
    (r"\bkindle (paperwhite|oasis|scribe)\b", "kindle {0}"),
    (r"\bthermomix (tm\d)\b", "thermomix {0}"),
    (r"\b(?:nike )?(dunk|air jordan|jordan) ?(low|high|mid|\d)?\b", "{0} {1}"),
    (r"\bnew balance (\d{3,4}r?)\b", "new balance {0}"),
]
_MODELES = [(re.compile(p), f) for p, f in MODELES]


def modele(titre: str) -> str | None:
    """« Apple iPhone 13 Pro 256 Go » -> "iphone 13" ; « LEGO Star Wars 75192 Faucon » -> "lego 75192".
    La version (pro, max...) n'est pas dans le modèle : elle est dans la signature."""
    t = norm(titre)
    for rx, fmt in _MODELES:
        m = rx.search(t)
        if m:
            g = [x.strip() if x else "" for x in m.groups()]
            return re.sub(r"\s+", " ", fmt.format(*g)).strip()
    return None


# --- Prix de revente sur Vinted ----------------------------------------------------
# vinted.json : relevé fait dans Chrome (annonces Vinted en ligne, 2 pages par produit), par modèle
# et version ; pour chacun, [nombre, p25, médiane, p75] en occasion ("o") et en neuf ("n").
import hashlib as _hl
import json as _json
from pathlib import Path as _Path

_VINTED = None


def _h(s: str) -> str:
    return _hl.sha256(s.encode()).hexdigest()[:16]


def prix_vinted(titre: str, neuf: bool | None = None) -> dict | None:
    """Prix auquel CE modèle (même version) se vend sur Vinted. neuf=None : d'après le titre."""
    global _VINTED
    if _VINTED is None:
        f = _Path(__file__).with_name("vinted.json")
        _VINTED = _json.loads(f.read_text()) if f.exists() else {}
    mod = modele(titre)
    if not mod or not _VINTED.get("prix"):
        return None
    sig = _parts(signature(titre))
    if neuf is None:
        neuf = sig["n"] == "1"
    v = sig["v"]
    essais = [v] + (v.split(",") if "," in v else [])
    choix = []
    for x in essais:
        d = _VINTED["prix"].get(_h(f"m:{mod}|{x}"))
        if not d:
            continue
        for etat in (("n", "o") if neuf else ("o",)):    # en neuf, à défaut, le prix d'occasion (prudent)
            st = d.get(etat)
            if st and st[0] >= MIN_SIMILAIRES:
                choix.append({"n": st[0], "p25": st[1], "mediane": st[2], "p75": st[3],
                              "neuf": etat == "n", "modele": mod, "date": _VINTED.get("date", "")})
                break
    return min(choix, key=lambda c: c["mediane"]) if choix else None
