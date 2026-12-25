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
    (r"\b(?:nike )?air force 1\b", "air force 1"),
    (r"\b(?:nike )?air max (1|90|95|97|plus|tn|270|dn)\b", "air max {0}"),
    (r"\btn\b.*\bnike\b|\bnike\b.*\btn\b", "air max tn"),
    (r"\b(?:nike )?(?:air )?jordan (\d{1,2}) ?(low|mid|high)?\b", "jordan {0} {1}"),
    (r"\b(?:nike )?tech fleece\b", "nike tech fleece"),
    (r"\badidas (samba|gazelle|campus|spezial|forum|superstar|stan smith|sl 72|handball)\b|\b(samba|gazelle|campus 00s?|spezial)\b", "adidas {0}{1}"),
    (r"\b(?:asics )?gel.?(1130|nyc|lyte iii|kayano 14|ds trainer)\b", "asics gel {0}"),
    (r"\bonitsuka (?:tiger )?(mexico 66)?\b", "onitsuka {0}"),
    (r"\b(?:converse )?chuck (?:taylor )?70\b", "converse chuck 70"),
    (r"\bvans (old skool|knu skool|sk8 hi)\b", "vans {0}"),
    (r"\bdr\.? ?martens? (1460|1461|2976|jadon|adrian)\b", "dr martens {0}"),
    (r"\bbirkenstock (boston|arizona|london)\b", "birkenstock {0}"),
    (r"\bugg (tasman|tazz|classic mini|ultra mini|classic)\b", "ugg {0}"),
    (r"\btimberland (6 ?inch|premium|euro hiker)\b|\btimberland\b", "timberland {0}"),
    (r"\bhoka (clifton|bondi|speedgoat|mach) ?(\d)?\b", "hoka {0} {1}"),
    (r"\b(?:thermomix )?(tm[567])\b", "thermomix {0}"),
    (r"\binsta ?360 (x\d|one x\d|go \d)\b", "insta360 {0}"),
    (r"\bfuji(?:film)? (x100[a-z]{0,2}|x.?t\d{1,2}|x.?s\d{1,2}|x.?e\d|instax mini \d{1,2})\b", "fujifilm {0}"),
    (r"\bnespresso (vertuo [a-z]+|essenza|citiz)\b", "nespresso {0}"),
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
    (r"\b(rtx|gtx|rx) ?(\d{3,4})( ti super| ti| super| xtx| xt)?\b", "{0} {1}{2}"),
    (r"\barc ?(b580|b570|a770|a750)\b", "arc {0}"),
    (r"\bryzen ?([579]) ?(\d{4}x3d|\d{4}x?)\b", "ryzen {0} {1}"),
    # périphériques gaming / bureautique
    (r"\b(?:logitech )?(?:g ?pro ?x? )?superlight ?(2)?\b", "logitech superlight {0}"),
    (r"\b(?:logitech )?mx (master|anywhere|keys) ?(\d)?(s)?\b", "logitech mx {0} {1}{2}"),
    (r"\blogitech (g) ?(\d{2,3})( x)?\b", "logitech {0}{1}{2}"),
    (r"\brazer (deathadder|viper|basilisk|blackshark|kraken|huntsman|blackwidow|barracuda)( v\d)?\b", "razer {0}{1}"),
    (r"\bsteelseries (arctis nova \d|arctis \d|apex pro|aerox \d|rival \d)\b", "steelseries {0}"),
    (r"\bhyperx cloud ?(ii|iii|alpha|2|3)?\b", "hyperx cloud {0}"),
    (r"\bcorsair (k\d{2}|hs\d{2}|virtuoso)\b", "corsair {0}"),
    (r"\bastro (a\d0)\b", "astro {0}"),
    (r"\bkeychron ([kqv]\d{1,2})\b", "keychron {0}"),
    (r"\bstream ?deck\b", "elgato stream deck"),
    (r"\bwooting (60he|80he|two he)\b", "wooting {0}"),
    (r"\bfanatec (csl dd|gt dd pro)\b", "fanatec {0}"),
    (r"\bthrustmaster (t\d{3}|t gt)\b", "thrustmaster {0}"),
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
MARQUES_VET = ["ralph lauren", "lacoste", "tommy hilfiger", "carhartt", "the north face", "patagonia",
    "arcteryx", "arc teryx", "stone island", "cp company", "c p company", "moncler", "canada goose", "barbour",
    "levis", "levi s", "stussy", "supreme", "burberry", "hugo boss", "calvin klein", "sandro", "maje",
    "ba sh", "sezane", "acne studios", "ami paris", "maison kitsune", "apc", "a p c", "fusalp", "napapijri",
    "columbia", "lululemon", "gant", "schott", "alpha industries", "dickies", "champion", "kenzo", "diesel",
    "pyrenex", "k way", "armor lux", "petit bateau", "jacquemus", "isabel marant", "longchamp", "michael kors",
    "coach", "nike", "adidas", "the kooples", "zadig voltaire", "reebok", "new balance", "salomon",
    "timberland", "fila", "kappa", "ellesse", "berghaus", "rab", "mammut", "helly hansen", "woolrich",
    "parajumpers", "peuterey", "save the duck", "uniqlo", "rouje", "sessun"]
TYPES_VET = {"pull": "pull", "pullover": "pull", "gilet": "pull", "cardigan": "pull", "sweat": "sweat",
    "sweatshirt": "sweat", "hoodie": "sweat", "veste": "veste", "jacket": "veste", "blouson": "veste",
    "doudoune": "doudoune", "puffer": "doudoune", "nuptse": "doudoune", "manteau": "manteau",
    "parka": "manteau", "trench": "manteau", "jean": "jean", "jeans": "jean", "chemise": "chemise",
    "polo": "polo", "t shirt": "t-shirt", "tee shirt": "t-shirt", "tshirt": "t-shirt", "robe": "robe",
    "jupe": "jupe", "pantalon": "pantalon", "jogging": "pantalon", "short": "short", "sac": "sac",
    "pliage": "sac", "polaire": "polaire", "fleece": "polaire", "softshell": "veste", "coupe vent": "veste",
    "gore tex": "veste", "chaussures": "chaussures", "baskets": "chaussures", "sneakers": "chaussures",
    "bonnet": "bonnet", "casquette": "casquette", "echarpe": "echarpe", "ensemble": "ensemble",
    "survetement": "ensemble", "maillot": "maillot", "bottes": "chaussures", "boots": "chaussures"}
_RX_MARQUE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, MARQUES_VET), key=len, reverse=True)) + r")\b")
_RX_TYPE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, TYPES_VET), key=len, reverse=True)) + r")\b")
_ALIAS = {"arc teryx": "arcteryx", "c p company": "cp company", "levi s": "levis", "a p c": "apc"}


def modele_vetement(t: str) -> str | None:
    m, ty = _RX_MARQUE.search(t), _RX_TYPE.search(t)
    if m and ty:
        return f"{_ALIAS.get(m.group(1), m.group(1))} {TYPES_VET[ty.group(1)]}"
    return None


_MODELES = [(re.compile(p), f) for p, f in MODELES]


_TEND = None


def modele_tendance(t: str) -> str | None:
    """Un des 1000 produits tendance (tendances.json) dont tous les mots sont dans le titre normalisé."""
    global _TEND
    if _TEND is None:
        prods = []
        for nom in ("tendances.json", "tendances_auto.json"):
            f = _Path(__file__).with_name(nom)
            prods += _json.loads(f.read_text()).get("produits", []) if f.exists() else []
        _TEND = sorted(((p["q"], [re.compile(r"\b" + re.escape(w)) for w in p["q"].split() if len(w) > 1 or w.isdigit()])
                        for p in prods), key=lambda x: -len(x[1]))
    for q, mots in _TEND:
        if mots and all(m.search(t) for m in mots):
            return q
    return None


def modele(titre: str) -> str | None:
    """« Apple iPhone 13 Pro 256 Go » -> "iphone 13" ; « LEGO Star Wars 75192 Faucon » -> "lego 75192".
    La version (pro, max...) n'est pas dans le modèle : elle est dans la signature."""
    t = norm(titre)
    for rx, fmt in _MODELES:
        m = rx.search(t)
        if m:
            g = [x.strip() if x else "" for x in m.groups()]
            return re.sub(r"\s+", " ", fmt.format(*g)).strip()
    return modele_tendance(t) or modele_vetement(t)


# --- Prix de revente sur Vinted ----------------------------------------------------
# vinted.json : relevé fait dans Chrome, par modèle et version. Pour chacun : [nombre, p10, p25, médiane]
# des annonces en « Très bon état » ("o") et neuves ("n"). La référence de revente est le p25 :
# un des moins chers de très bonne qualité, le prix qu'il faut afficher pour vendre vite.
import hashlib as _hl
import json as _json
from pathlib import Path as _Path

_VINTED = None


def _h(s: str) -> str:
    return _hl.sha256(s.encode()).hexdigest()[:16]


def prix_vinted(titre: str, neuf: bool | None = None) -> dict | None:
    """Prix de revente Vinted de CE modèle (même version). neuf=None : d'après le titre."""
    global _VINTED
    if _VINTED is None:
        f = _Path(__file__).with_name("vinted.json")
        _VINTED = _json.loads(f.read_text()) if f.exists() else {}
    mod = modele(titre)
    if not mod or not _VINTED.get("prix"):
        return None
    # Cartes graphiques et processeurs : sur Vinted, noyés sous les PC complets et portables
    # (« RTX 5070 » à 900 €), donc pas de cote fiable.
    if re.match(r"(rtx|gtx|rx|arc|ryzen) ", mod):
        return None
    # Taille enfant, copie, lot : ce n'est pas le produit coté
    if re.search(r"\b(enfants?|kids?|bebe|junior|fille|garcon|\d{1,2} ?ans|imitation|replique|copie|inspired|"
                 r"style|lot|pour pieces|hs|en panne|boite vide)\b", norm(titre)):
        return None
    # Jeu, manette ou accessoire d'une console : pas le prix de la console
    if re.search(r"\b(sur|pour) (la |nintendo )?(switch|ps[345]|playstation|xbox)|\b(jeux?|dematerialise|manettes?|"
                 r"chargeur|coque|housse|etui|cable|support|station)\b", norm(titre)) and \
            re.match(r"(switch|ps[345]|xbox|steam deck|playstation|quest|rog ally)", mod):
        return None
    sig = _parts(signature(titre))
    if neuf is None:
        neuf = sig["n"] == "1"
    v = sig["v"] if mod not in (modele_vetement(norm(titre)), modele_tendance(norm(titre))) else ""   # les vêtements n'ont pas de version
    essais = [v] + (v.split(",") if "," in v else [])
    choix = []
    for x in essais:
        d = _VINTED["prix"].get(_h(f"m:{mod}|{x}"))
        if not d:
            continue
        for etat in (("n", "o") if neuf else ("o",)):    # en neuf, à défaut, le très bon état (prudent)
            st = d.get(etat)
            if st and st[0] >= MIN_SIMILAIRES:
                choix.append({"n": st[0], "p10": st[1], "ref": st[2], "mediane": st[3],
                              "neuf": etat == "n", "modele": mod, "date": _VINTED.get("date", "")})
                break
    return min(choix, key=lambda c: c["ref"]) if choix else None
