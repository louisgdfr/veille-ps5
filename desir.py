"""
Filtre « est-ce que les jeunes en veulent vraiment ? », commun aux promos et à Leboncoin.

Une grosse remise ne suffit pas : des pneus à -60 % ne se revendent pas. Une alerte ne part que si
le produit est dans une des familles ci-dessous ET qu'il a une cote Vinted mesurée.
Pour ajouter une famille : une ligne dans FAMILLES. (nom affiché, motif, note d'envie de 1 à 3)
"""
import re

import comparables as comp

FAMILLES = [
    ("Console", r"\b(ps5|playstation 5|playstation portal|switch 2|switch oled|nintendo switch|steam deck|rog ally|"
                r"legion go|xbox series|meta quest)\b", 3),
    ("Apple", r"\b(iphone (1[2-9]|[2-9]\d)|airpods|macbook (air|pro)|ipad|apple watch)\b", 3),
    ("Cartes à collectionner", r"\b(pokemon|one piece)\b.*\b(etb|coffret|display|booster|bundle|elite trainer|"
                               r"dresseur d elite|tripack|premium|upc)\b", 3),
    ("Sneakers", r"\b(jordan \d{1,2}|air jordan|dunk (low|high)|new balance (530|550|740|1906r?|2002r?|9060|99\d)|"
                 r"samba|gazelle|campus 00s?|spezial|asics gel|gel (1130|nyc|kayano)|salomon xt|air max (95|97|plus|tn)|"
                 r"onitsuka|ugg (tasman|tazz|ultra mini))\b", 3),
    ("Streetwear", r"\b(nuptse|arc ?teryx|stone island|cp company|moncler|canada goose|carhartt|stussy|supreme|"
                   r"tech fleece|ralph lauren|the north face|patagonia|ami paris|jacquemus|corteiz)\b", 2),
    ("Beauté / cheveux", r"\b(dyson (airwrap|supersonic|airstrait)|ghd|shark flexstyle)\b", 3),
    ("Photo / vidéo", r"\b(instax|fuji(film)? x|insta ?360|dji (osmo|mini|air|avata|neo|flip)|osmo (pocket|action)|gopro|"
                      r"canon (g7|eos r|ixus)|sony (zv|a6\d{3}|a7))\b", 3),
    ("Son", r"\b(marshall|jbl (charge|flip|xtreme|boombox|partybox)|sony (wh|wf|xm)|wh ?1000|bose|beats|sonos)\b", 2),
    ("Lunettes connectées", r"\bray ?ban (x )?meta\b", 3),
    ("LEGO de collection", r"\blego\b.*\b(star wars|icons|ideas|ucs|technic|harry potter|botanicals?|botanique|"
                           r"marvel|speed champions)\b", 2),
    ("Platine / DJ", r"\b(platine vinyle|tourne disque|pioneer dj|ddj|audio technica (at )?lp|numark|crosley|controleur dj)\b", 2),
    ("Coffret cadeau", r"\b(smartbox|wonderbox|dakotabox|vivabox)\b", 2),
    ("Setup gaming", r"\b(superlight|wooting|dualsense|stream ?deck|razer viper|arctis nova)\b", 2),
]
_RX = [(nom, re.compile(p), note) for nom, p, note in FAMILLES]

# Même dans une bonne famille : accessoires, enfants, consommables, produits dérivés
NON = re.compile(r"\b(abonnement|dematerialise|cle steam|pneus?|reifen|sommerreifen|winterreifen|batteries?|akku|filament|coque|housse|etui|cable|chargeur|"
                 r"verre trempe|bracelet|support|station de charge|dessin|coloriage|crayola|malette|mallette|peluche|"
                 r"figurine|livre|editions?|pyjama|chaussettes|mug|enfants?|kids?|kinder|bebe|junior|jeux? (switch|ps5|xbox)|"
                 r"pour (switch|ps5|xbox|iphone|ipad|airpods))\b")

MAX_PAR_JOUR = 5          # au-delà, seules les alertes exceptionnelles passent (voir EXCEPTION)
EXCEPTION = 60            # € de marge : passe toujours, même si le quota du jour est atteint
PLANCHER = 0.35           # sous 35 % de la cote : presque toujours une arnaque, une copie ou une pièce


def famille(titre: str) -> tuple[str, int] | None:
    """(famille, note d'envie) si le produit est recherché, sinon None."""
    t = comp.norm(titre)
    if NON.search(t):
        return None
    return next(((nom, note) for nom, rx, note in _RX if rx.search(t)), None)


def interet(marge: float, cout: float, note: int) -> float:
    """Classe les alertes d'un même passage : la marge en euros d'abord, pondérée par l'envie."""
    return marge * (1 + 0.25 * (note - 1)) * min(1.5, 1 + marge / max(cout, 1) / 4)


def reste_du_quota() -> int:
    import recap
    c = recap._maj(lambda d: dict(d["compteurs"]))
    return MAX_PAR_JOUR - c.get("revente", 0) - c.get("leboncoin", 0)


if __name__ == "__main__":            # vérification rapide : python3 desir.py
    oui = ["Apple AirPods Pro 2 USB-C", "Nike Dunk Low Panda", "Console PS5 Slim", "Dyson Airwrap Complete",
           "Pokémon coffret dresseur d'élite EV10", "LEGO Star Wars 75192 Faucon Millenium", "Fujifilm Instax Mini 12",
           "Doudoune The North Face Nuptse 1996", "Nintendo Switch 2", "Ray-Ban Meta Wayfarer", "iPhone 13 128 Go", "Platine vinyle Audio-Technica AT-LP60X", "Pioneer DJ DDJ-FLX4", "Coffret Smartbox Week-end"]
    non = ["Michelin 255/40 ZR21 105Y XL Sommerreifen Reifen", "SUNLU 3D Druck Filament 1kg Easy PA",
           "Batterie externe Anker 20000 mAh", "Coffret Kit Dessin Artiste Crayola Pokémon - Malette de Dessin",
           "The Force of Creativity - Standard Edition (Lego Star Wars)", "Coque iPhone 13", "Batterie Bosch 12V 70Ah",
           "LEGO Creator 3-in-1 Magisches Einhorn (31140)", "Perceuse Makita 18V", "Pneu hiver Goodyear"]
    faux = [t for t in oui if not famille(t)] + [t for t in non if famille(t)]
    print("ERREURS : " + str(faux) if faux else f"OK ({len(oui) + len(non)} cas)")
    raise SystemExit(bool(faux))
