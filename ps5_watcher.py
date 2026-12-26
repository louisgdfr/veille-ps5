#!/usr/bin/env python3
"""
Agent de veille : PS5 Slim Édition Digitale NEUVE, < 650 €, vendeur fiable.
Envoie une alerte (Telegram / e-mail / SMS) dès qu'une offre correspondante apparaît.

Sources :
  1. Flux RSS Dealabs (groupe "ps5-slim") : bons plans signalés par la communauté,
     avec le nom du marchand et le prix.
  2. (optionnel) Pages produit de revendeurs listées dans config.json :
     lecture des données schema.org (JSON-LD) -> prix, stock, état, vendeur.

Aucune dépendance externe : Python 3 standard uniquement.
Usage :
  python3 ps5_watcher.py            # une passe de vérification
  python3 ps5_watcher.py --test-sms # envoie un SMS de test
  python3 ps5_watcher.py --dry-run  # affiche les offres sans envoyer de SMS
  python3 ps5_watcher.py --telegram-setup  # connecte le bot Telegram
"""
import base64
import json
import re
import smtplib
import ssl
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.message import EmailMessage
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"
STATE_PATH = BASE / "seen.json"
LOG_PATH = BASE / "watcher.log"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
PEPPER_NS = "{http://www.pepper.com/rss}"

# Python.org sur macOS n'a pas de certificats : on utilise ceux du système.
_CA = "/etc/ssl/cert.pem"
SSL_CTX = ssl.create_default_context(cafile=_CA) if Path(_CA).exists() else ssl.create_default_context()
_opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=SSL_CTX))
urllib.request.install_opener(_opener)

# --- Filtres -----------------------------------------------------------------

# Marchands considérés comme fiables (vente directe, pas de marketplace).
TRUSTED_MERCHANTS = {
    "amazon", "fnac", "darty", "boulanger", "cdiscount", "e.leclerc", "leclerc",
    "carrefour", "auchan", "micromania", "playstation direct", "playstation store",
    "sony", "ldlc", "cultura", "intermarche", "magasins u", "systeme u", "e.leclerc",
    "rue du commerce", "grosbill", "materiel.net", "but", "conforama", "electro depot",
}

# Mots qui disqualifient une offre (occasion, marketplace, accessoire, mauvais modèle...).
EXCLUDE = [
    "vendeur tiers", "marketplace", "reconditionn", "occasion", "seconde main",
    "comme neuf", "very good", "tres bon etat", "bon etat", "back market", "backmarket",
    "ps5 pro", "playstation 5 pro", "avec lecteur", "edition standard", "standard",
    "lecteur blu", "lecteur de disque", "lecteur seul", "manette seule", "dualsense",
    "coque", "skin", "sticker", "support", "stand", "chargeur", "cover", "facade",
    "station de charge", "casque seul", "portal", "jeu seul", "rakuten", "ebay",
    "vinted", "leboncoin", "location",
]

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()

def is_ps5_digital(title: str) -> bool:
    t = norm(title)
    if not re.search(r"\bps5\b|playstation ?5", t):
        return False
    digital = re.search(r"digital|numerique|sans lecteur|cfi-20\d\d ?b", t)
    if not digital:
        return False
    # "avec lecteur" exclu, mais "sans lecteur" autorisé
    t_check = t.replace("sans lecteur", "")
    return not any(bad in t_check for bad in EXCLUDE)

# Offres réservées à des magasins précis : gardées seulement en Île-de-France (pas de voiture).
DEPTS_IDF = {"75", "77", "78", "91", "92", "93", "94", "95"}
VILLES_IDF = re.compile(r"\b(paris|ile de france|idf|montigny|montesson|velizy|rosny|creteil|cergy|"
                        r"la defense|boulogne|saint denis|nanterre|versailles|evry|massy|ivry)\b")

def hors_zone(title: str) -> bool:
    """Vrai si l'offre n'est valable que dans des magasins loin de Paris."""
    t = norm(title)
    depts = re.findall(r"\((\d{2})\)", t)
    if depts:
        return not any(d in DEPTS_IDF for d in depts)
    if re.search(r"selection de (magasins|villes)|certains magasins|magasins participants", t):
        return False                      # peut-être près de chez toi : on garde, avec la mention
    return False

def fidelite(title: str) -> float:
    """Montant crédité sur une carte fidélité (« via 50€ sur la carte ») : ce n'est pas une remise en caisse."""
    t = norm(title)
    m = re.search(r"(\d+(?:[.,]\d+)?) ?(?:€|e|eur|euros?)? (?:sur|de|en)? ?(?:la |ta |votre )?(?:carte|fidelite|cagnott)", t)
    return float(m.group(1).replace(",", ".")) if m and re.search(r"carte|fidelite|cagnott", t) else 0.0

def is_trusted(merchant: str) -> bool:
    m = norm(merchant)
    return any(tm in m for tm in TRUSTED_MERCHANTS)

def parse_price(s) -> float | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    m = re.search(r"(\d[\d\s.]*)(?:[,.](\d{1,2}))?", str(s).replace(" ", " "))
    if not m:
        return None
    ent = re.sub(r"[\s.]", "", m.group(1))
    return float(f"{ent}.{m.group(2) or '0'}")

# --- Utilitaires -------------------------------------------------------------

def log(msg: str):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def fetch(url: str, timeout=20) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    # Au réveil du Mac, le Wi-Fi met quelques secondes à revenir : on réessaie.
    for essai in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode(r.headers.get_content_charset() or "utf-8", "replace")
        except urllib.error.URLError as e:
            if essai == 3 or getattr(e, "code", None):
                raise
            time.sleep(15)

def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default

# --- Source 1 : Dealabs ------------------------------------------------------

def check_dealabs(feed_url: str, max_price: float, max_age_h: float):
    offers = []
    root = ET.fromstring(fetch(feed_url))
    now = time.time()
    for item in root.iter("item"):
        title = item.findtext("title") or ""
        link = item.findtext("link") or ""
        merchant_el = item.find(PEPPER_NS + "merchant")
        merchant = merchant_el.get("name", "") if merchant_el is not None else ""
        price = parse_price(merchant_el.get("price")) if merchant_el is not None else None
        pub = item.findtext("pubDate") or ""
        try:
            from email.utils import parsedate_to_datetime
            age_h = (now - parsedate_to_datetime(pub).timestamp()) / 3600
        except Exception:
            age_h = 0
        if age_h > max_age_h:
            continue
        if not is_ps5_digital(title):
            continue
        if not merchant or not is_trusted(merchant):
            continue
        if hors_zone(title):
            continue
        if price is None or price > max_price or price < 150:  # <150 € = suspect
            continue
        # le lien varie selon le flux (utm_...) : on l'identifie sans ses paramètres
        clean = link.split("?", 1)[0]
        offers.append({"id": clean, "title": title, "merchant": merchant,
                       "price": price, "url": clean, "source": "Dealabs"})
    return offers

# --- Source 2 : pages produit (JSON-LD schema.org) ---------------------------

def _iter_ld(obj):
    if isinstance(obj, list):
        for o in obj:
            yield from _iter_ld(o)
    elif isinstance(obj, dict):
        yield obj
        for k in ("@graph", "offers", "itemListElement"):
            if k in obj:
                yield from _iter_ld(obj[k])

def check_product_page(entry: dict, max_price: float):
    url, merchant = entry["url"], entry["merchant"]
    html = fetch(url)
    offers = []
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>',
                            html, re.S | re.I):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        name = ""
        for node in _iter_ld(data):
            typ = str(node.get("@type", ""))
            if "Product" in typ:
                name = node.get("name", name)
            if "Offer" not in typ:
                continue
            price = parse_price(node.get("price") or node.get("lowPrice"))
            avail = str(node.get("availability", ""))
            cond = str(node.get("itemCondition", "NewCondition"))
            seller = node.get("seller", {})
            seller = seller.get("name", "") if isinstance(seller, dict) else str(seller)
            if "InStock" not in avail and "LimitedAvailability" not in avail:
                continue
            if "New" not in cond:
                continue
            if seller and not is_trusted(seller):
                continue
            if price is None or price > max_price or price < 150:
                continue
            offers.append({"id": f"{url}|{price}", "title": name or entry.get("label", "PS5 Digital"),
                           "merchant": merchant, "price": price, "url": url,
                           "source": "Page produit"})
    return offers[:1]

# --- Envoi SMS ---------------------------------------------------------------

def send_sms(cfg: dict, text: str):
    sms = cfg["sms"]
    provider = sms.get("provider", "twilio")
    if provider == "free":
        # API Free Mobile : envoie uniquement vers la ligne Free du titulaire.
        q = urllib.parse.urlencode({"user": sms["free_user"], "pass": sms["free_pass"], "msg": text})
        urllib.request.urlopen(f"https://smsapi.free-mobile.fr/sendmsg?{q}", timeout=20)
    elif provider == "twilio":
        sid, token = sms["twilio_sid"], sms["twilio_token"]
        data = urllib.parse.urlencode({"To": sms["to"], "From": sms["twilio_from"],
                                       "Body": text}).encode()
        req = urllib.request.Request(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", data=data)
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{sid}:{token}".encode()).decode())
        urllib.request.urlopen(req, timeout=20)
    else:
        raise ValueError(f"Fournisseur SMS inconnu : {provider}")

def _telegram(token: str, method: str, data: dict | None = None) -> dict:
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",
                                 data=urllib.parse.urlencode(data).encode() if data else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Telegram {e.code} : {e.read().decode('utf-8', 'replace')[:200]}") from None

def telegram_ok(cfg: dict, canal: str = "ps5") -> bool:
    t = (cfg.get("telegram_revente") if canal == "revente" else None) or cfg.get("telegram") or {}
    return bool(t.get("token") and t.get("chat_id"))

def send_telegram(cfg: dict, text: str, buttons: list | None = None, canal: str = "ps5"):
    """Message dans la discussion avec ton bot Telegram (gratuit, API officielle).
    canal « revente » : bot Agent Revente s'il est configuré, sinon le bot PS5.
    buttons : [(libellé, url), ...] affichés sous le message, un appui ouvre le lien."""
    rv = cfg.get("telegram_revente") or {}
    t = rv if canal == "revente" and rv.get("token") and rv.get("chat_id") else cfg["telegram"]
    data = {"chat_id": t["chat_id"], "text": text, "disable_web_page_preview": "true"}
    rows = [[{"text": label, "url": url}] for label, url in (buttons or []) if url.startswith("https://")]
    if rows:
        data["reply_markup"] = json.dumps({"inline_keyboard": rows})
    _telegram(t["token"], "sendMessage", data)

def telegram_setup(prefixe: str = "TELEGRAM", bienvenue: str = ""):
    """Demande le token du bot, trouve ta discussion et enregistre tout en secrets GitHub."""
    import getpass
    if "--presse-papiers" in sys.argv:   # sans terminal interactif : token copié depuis BotFather
        token = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout.strip()
        if not re.fullmatch(r"\d+:[\w-]{30,}", token):
            sys.exit("Le presse-papiers ne contient pas de token BotFather : copie-le puis relance.")
    else:
        token = getpass.getpass("Token donné par @BotFather (rien ne s'affiche, c'est normal) : ").strip()
    me = _telegram(token, "getMe")["result"]
    if "--presse-papiers" not in sys.argv:
        input(f"Ouvre Telegram, va sur @{me['username']}, appuie sur Démarrer (/start), puis Entrée ici...")
    chats = [u["message"]["chat"] for u in _telegram(token, "getUpdates")["result"] if "message" in u]
    if not chats:
        sys.exit(f"Aucun message reçu par @{me['username']} : ouvre-le dans Telegram, appuie sur Démarrer, puis relance.")
    chat_id = str(chats[-1]["id"])
    for name, val in ((f"{prefixe}_TOKEN", token), (f"{prefixe}_CHAT_ID", chat_id)):
        subprocess.run(["gh", "secret", "set", name], input=val, text=True, check=True, cwd=BASE)
    _telegram(token, "sendMessage", {"chat_id": chat_id, "text": bienvenue or "✅ Agent PS5 connecté. Je t'écris dès qu'une PS5 Digitale passe sous le prix."})
    print("C'est bon : secrets enregistrés et message de bienvenue envoyé.")

def send_email(cfg: dict, subject: str, body: str):
    e = dict(cfg["email"])
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, e["from"], e["to"]
    msg.set_content(body)
    with smtplib.SMTP_SSL(e.get("smtp_host", "smtp.gmail.com"), int(e.get("smtp_port", 465)),
                          context=SSL_CTX, timeout=30) as srv:
        srv.login(e["from"], e["password"])
        srv.send_message(msg)

def _configured(section: dict | None) -> bool:
    return bool(section) and not any("XXX" in str(v) or "VOTRE" in str(v) or "IDENTIFIANT" in str(v)
                                     or str(v).startswith("ACxxx") for v in section.values())

def notify(cfg: dict, o: dict | None, text: str):
    """Envoie l'alerte par e-mail et/ou SMS selon ce qui est configuré."""
    sent = []
    # Alerte locale macOS : notification avec son + ouverture de l'offre dans le navigateur.
    if cfg.get("mac_alert", True) and sys.platform == "darwin":
        titre = f"PS5 Digitale {o['price']:.0f} EUR - {o['merchant']}" if o else "Test agent PS5"
        safe = lambda x: x.replace("\\", "").replace('"', "'")
        subprocess.run(["osascript", "-e",
                        f'display notification "{safe(o["title"][:100]) if o else "Les alertes fonctionnent"}" '
                        f'with title "{safe(titre)}" sound name "Glass"'], check=False)
        if o and o["url"].startswith("https://"):
            subprocess.run(["open", o["url"]], check=False)
        sent.append("notification Mac")
    tg = cfg.get("telegram") or {}
    if tg.get("token") and tg.get("chat_id"):
        buttons = [("🛒 Exemple de bouton : ouvrir Dealabs", "https://www.dealabs.com")]
        if o:
            buttons = [(f"🛒 Acheter chez {o['merchant']}", direct_link(o))]
            if direct_link(o) != o["url"]:
                buttons.append(("ℹ️ Avis Dealabs", o["url"]))
        send_telegram(cfg, text, buttons)
        sent.append("Telegram")
    if _configured(cfg.get("email")) and "Telegram" not in sent:   # e-mail seulement en secours de Telegram
        subj = (f"PS5 Slim Digitale à {o['price']:.0f} € chez {o['merchant']}" if o
                else "Test agent PS5")
        send_email(cfg, subj, text)
        sent.append("e-mail")
    if _configured(cfg.get("sms")):
        send_sms(cfg, text)
        sent.append("SMS")
    if not sent:
        raise RuntimeError("Aucun canal d'alerte (Telegram, e-mail, SMS) configuré dans config.json")
    return sent

# Sites officiels des marchands fiables : le lien direct n'est donné que s'il pointe ici.
OFFICIAL_DOMAINS = (
    "amazon.fr", "fnac.com", "darty.com", "boulanger.com", "cdiscount.com", "e.leclerc",
    "carrefour.fr", "auchan.fr", "micromania.fr", "playstation.com", "ldlc.com", "cultura.com",
    "intermarche.com", "coursesu.com", "magasins-u.com", "rueducommerce.fr", "grosbill.com",
    "materiel.net", "but.fr", "conforama.fr", "electrodepot.fr",
)

def is_official(url: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return url.startswith("https://") and any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS)

# Pages produit officielles de la PS5 Slim Digitale, vérifiées à la main.
# (Dealabs interdit aux robots sa redirection /visit/ : on ne la suit plus.)
PS5_PAGES = {
    "fnac": "https://www.fnac.com/Console-Sony-PS5-Slim-Edition-Digital-Blanc/a21985466",
    "cdiscount": "https://www.cdiscount.com/jeux-pc-video-console/ps5/console-playstation-5-edition-digitale-modele-s/f-1035001-ps5digchassise.html",
}

def direct_link(o: dict) -> str:
    """Lien vers la page produit du marchand si on la connaît, sinon le lien Dealabs
    (son bouton « Voir le deal » mène au marchand en un clic)."""
    m = norm(o.get("merchant", ""))
    for nom, url in PS5_PAGES.items():
        if nom in m and is_official(url):
            return url
    return o["url"]

def live_price(url: str) -> tuple[float | None, bool | None]:
    """Prix et stock affichés en ce moment sur la page du marchand (données schema.org).
    (None, None) si la page est illisible (beaucoup de sites bloquent les robots)."""
    try:
        html = fetch(url)
    except Exception:
        return None, None
    prices, in_stock = [], None
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        for node in _iter_ld(data):
            if "Offer" not in str(node.get("@type", "")):
                continue
            pr = parse_price(node.get("price") or node.get("lowPrice"))
            avail = str(node.get("availability", ""))
            if pr:
                prices.append(pr)
            if avail:
                ok = "InStock" in avail or "LimitedAvailability" in avail
                in_stock = ok or bool(in_stock)
    return (min(prices) if prices else None), in_stock

def still_valid(o: dict, max_price: float) -> bool:
    """Écarte les offres expirées : Dealabs les garde dans ses flux RSS après la fin du deal."""
    if o.get("source") == "Dealabs":
        try:
            page = fetch(o["url"])
            if re.search(r'"isExpired":true', page):
                return False
            end = re.search(r'"endDate":\{"timestamp":(\d+)', page)
            if end and int(end.group(1)) < time.time():
                return False
        except Exception as e:
            log(f"Statut Dealabs illisible ({e!r}) : offre gardée")
    link = direct_link(o)
    if link != o["url"] or o.get("source") != "Dealabs":
        price, stock = live_price(link)
        if stock is False:
            return False
        if price is not None:
            if price > max_price:
                return False
            o["price"] = price          # prix réel du moment
    return True

def format_sms(o: dict) -> str:
    link = direct_link(o)
    fid = fidelite(o["title"])
    prix = f"💶 {o['price']:.2f} € chez {o['merchant']}"
    if fid:
        prix += f"\n⚠️ Dont {fid:.0f} € en carte fidélité : tu paies {o['price'] + fid:.2f} € en caisse"
    lines = [f"🎮 PS5 Slim Digitale NEUVE dispo !", prix, o["title"][:80], f"🛒 Acheter : {link}"]
    if re.search(r"selection de (magasins|villes)|certains magasins", norm(o["title"])):
        lines.insert(3, "📍 Seulement dans certains magasins : vérifie qu'il y en a un près de chez toi")
    if link != o["url"]:
        lines.append(f"ℹ️ Avis Dealabs : {o['url']}")
    return "\n".join(lines)

# --- Main --------------------------------------------------------------------

def load_config():
    import os
    cfg = load_json(CONFIG_PATH, None)
    if cfg is None:
        sys.exit("config.json introuvable ou invalide.")
    # En ligne (GitHub Actions), les secrets viennent de l'environnement, jamais du fichier.
    if os.environ.get("EMAIL_ADDR"):
        cfg.setdefault("email", {}).update({"to": os.environ["EMAIL_ADDR"], "from": os.environ["EMAIL_ADDR"]})
    if os.environ.get("SMTP_PASSWORD"):
        cfg.setdefault("email", {})["password"] = os.environ["SMTP_PASSWORD"]
    for var, sect, key in (("TELEGRAM_TOKEN", "telegram", "token"), ("TELEGRAM_CHAT_ID", "telegram", "chat_id"),
                           ("REVENTE_TOKEN", "telegram_revente", "token"),
                           ("REVENTE_CHAT_ID", "telegram_revente", "chat_id"),
                           ("PEPITES_TOKEN", "telegram_pepites", "token"),
                           ("PEPITES_CHAT_ID", "telegram_pepites", "chat_id")):
        if os.environ.get(var):
            cfg.setdefault(sect, {})[key] = os.environ[var]
    return cfg

def collect_offers(cfg: dict) -> list:
    max_price = float(cfg.get("max_price", 750))
    found = []
    feeds = cfg.get("dealabs_feeds") or [cfg.get("dealabs_feed", "https://www.dealabs.com/rss/groupe/ps5-slim")]
    erreurs = 0
    for feed in feeds:
        try:
            found += check_dealabs(feed, max_price, float(cfg.get("max_deal_age_hours", 48)))
        except Exception as e:
            erreurs += 1
            log(f"Dealabs ({feed.rsplit('/', 1)[-1]}) : erreur {e!r}")
    cfg["_flux_en_panne"] = erreurs == len(feeds)
    for entry in cfg.get("product_pages", []):
        try:
            found += check_product_page(entry, max_price)
        except Exception as e:
            log(f"{entry.get('merchant')} : erreur {e!r}")
    # une même offre peut apparaître dans plusieurs flux
    found = list({o["id"]: o for o in found}.values())
    valid = [o for o in found if still_valid(o, max_price)]
    if len(valid) < len(found):
        log(f"{len(found) - len(valid)} offre(s) expirée(s) ou plus au bon prix écartée(s).")
    return valid

def load_seen() -> dict:
    seen = load_json(STATE_PATH, {})
    return {(k.split("?", 1)[0] if "dealabs.com" in k else k): v for k, v in seen.items()}

def save_seen(seen: dict):
    # On oublie les offres de plus de 7 jours (une remise en stock sera re-signalée).
    cutoff = time.time() - 7 * 86400
    STATE_PATH.write_text(json.dumps({k: v for k, v in seen.items() if v > cutoff}, indent=1),
                          encoding="utf-8")

def run_check(cfg: dict, dry: bool = False):
    seen = load_seen()
    found = collect_offers(cfg)
    new = [o for o in found if o["id"] not in seen]
    if not new:
        log(f"Rien de nouveau ({len(found)} offre(s) déjà signalée(s)).")
    for o in new:
        msg = format_sms(o)
        if dry:
            log("[dry-run] " + msg.replace("\n", " | "))
            continue
        try:
            sent = notify(cfg, o, msg)
            __import__("recap").noter("ps5")
            seen[o["id"]] = time.time()
            log(f"ALERTE ({', '.join(sent)}) : " + msg.replace("\n", " | "))
        except Exception as e:
            log(f"ALERTE NON ENVOYÉE : {e!r} :: " + msg.replace("\n", " | "))
    if not dry:
        save_seen(seen)
    if cfg.get("_flux_en_panne"):
        sys.exit(2)                      # tous les flux Dealabs illisibles : le garde-fou prévient

# --- Réponses aux questions sur Telegram ------------------------------------

HELP = ("👋 Je suis l'agent PS5. Je surveille Dealabs toutes les 3 minutes et je t'écris dès qu'une "
        "PS5 Slim Digitale NEUVE passe sous {prix:.0f} € chez un vendeur fiable.\n\n"
        "Pose-moi n'importe quelle question (« du nouveau ? », « y a quoi ? »…) : je vérifie à "
        "l'instant et je te réponds.")

def answer(cfg: dict) -> str:
    offers = sorted(collect_offers(cfg), key=lambda o: o["price"])
    heure = time.strftime("%H:%M")
    if not offers:
        return (f"Non, rien pour l'instant 🙁\nAucune PS5 Slim Digitale neuve sous "
                f"{float(cfg.get('max_price', 750)):.0f} € chez un vendeur fiable (vérifié à {heure}).\n"
                "Je te préviens dès que ça bouge.")
    seen = load_seen()
    parts = [f"Oui ! {len(offers)} offre(s) en ce moment (vérifié à {heure}) :"]
    for o in offers[:5]:
        parts.append(f"\n💶 {o['price']:.2f} € chez {o['merchant']}\n{o['title'][:70]}\n🛒 {direct_link(o)}")
        seen.setdefault(o["id"], time.time())   # pas de double alerte juste après
    save_seen(seen)
    return "\n".join(parts)

def listen(cfg: dict, seconds: float):
    """Pendant `seconds`, répond tout de suite aux messages envoyés au bot."""
    tg = cfg.get("telegram") or {}
    token, owner = tg.get("token"), str(tg.get("chat_id", ""))
    if not (token and owner):
        time.sleep(seconds)
        return
    end = time.time() + seconds
    offset = None
    while (left := end - time.time()) > 1:
        try:
            params = {"timeout": int(min(25, left)), "allowed_updates": '["message"]'}
            if offset:
                params["offset"] = offset
            ups = _telegram(token, "getUpdates", params)["result"]
        except Exception as e:
            log(f"Telegram : erreur {e!r}")
            time.sleep(min(10, max(left - 1, 0)))
            continue
        for u in ups:
            offset = u["update_id"] + 1
            m = u.get("message") or {}
            chat = str(m.get("chat", {}).get("id", ""))
            if chat != owner:            # le bot ne répond qu'à toi
                continue
            text = (m.get("text") or "").strip().lower()
            try:
                reply = (HELP.format(prix=float(cfg.get("max_price", 750))) if text in ("/start", "/aide", "aide", "/help")
                         else answer(cfg))
                _telegram(token, "sendMessage", {"chat_id": owner, "text": reply,
                                                 "disable_web_page_preview": "true"})
                log(f"Réponse Telegram à « {text[:40]} »")
            except Exception as e:
                log(f"Réponse Telegram impossible : {e!r}")
    if offset:   # confirme les messages traités
        try:
            _telegram(token, "getUpdates", {"offset": offset, "timeout": 0})
        except Exception:
            pass

def main():
    if "--telegram-setup" in sys.argv:
        telegram_setup()
        return
    if "--pepites-setup" in sys.argv:
        telegram_setup("PEPITES", "💎 Agent Pépites connecté. Je t'envoie ici 5 gadgets à fort potentiel par jour, "
                                  "et les Reels Instagram quand tu valides.")
        return
    cfg = load_config()
    if "--test-sms" in sys.argv:
        sent = notify(cfg, None, "Test agent PS5 : les alertes fonctionnent.")
        log(f"Test envoyé par {', '.join(sent)}.")
        return
    if "--listen" in sys.argv:
        listen(cfg, float(sys.argv[sys.argv.index("--listen") + 1]))
        return
    run_check(cfg, dry="--dry-run" in sys.argv)

if __name__ == "__main__":
    main()
