import re, time, socket, urllib.request, urllib.parse, urllib.robotparser
socket.setdefaulttimeout(15)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
Q = "ps5 digital"
SITES = {
 "fnac": "https://www.fnac.com/Console-Sony-PS5-Slim-Edition-Digital-Blanc/a21985466/w-4",
 "cdiscount_d": "https://www.cdiscount.com/jeux-pc-video-console/ps5/console-playstation-5-edition-digitale-modele-s/f-1035001-ps5digchassisd.html",
 "cdiscount_e": "https://www.cdiscount.com/jeux-pc-video-console/ps5/console-playstation-5-edition-digitale-modele-s/f-1035001-ps5digchassise.html",
 "boulanger": "https://www.boulanger.com/ref/1228868",
 "darty": "https://www.darty.com/nav/achat/console_jeux/univers_ps5/console_ps5/sony_ps5_digital_e.html",
 "carrefour": "https://www.carrefour.fr/p/console-ps5-slim-edition-digital-sony-0711719020837",
 "leclerc": "https://www.e.leclerc/fp/console-playstation-5-edition-numerique-modele-slim-ps5-0711719020837",
 "ldlc": "https://www.ldlc.com/fiche/PB00583327.html",
 "rakuten": "https://fr.shopping.rakuten.com/mfp/9799998/console-sony-playstation-5-slim",
 "playstation_direct": "https://direct.playstation.com/fr-fr/buy-consoles/playstation5-digital-edition-console-slim",
 "auchan_rech": "https://www.auchan.fr/recherche?text=ps5%20digital",
 "micromania": "https://www.micromania.fr/p/playstation-5-modele-slim-edition-numerique-occasion-143077.html",
}
for nom, modele in SITES.items():
    url = modele.format(q=urllib.parse.quote(Q))
    p = urllib.parse.urlparse(url)
    rp = urllib.robotparser.RobotFileParser(f"{p.scheme}://{p.netloc}/robots.txt")
    try: rp.read(); ok_robots = rp.can_fetch("*", url)
    except Exception: ok_robots = "?"
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "fr-FR"}), timeout=20)
        h = r.read().decode("utf-8", "replace"); code = r.status
    except urllib.error.HTTPError as e: h, code = "", e.code
    except Exception as e: h, code = "", type(e).__name__
    prix = len(re.findall(r"\d{2,3}[,.]\d{2}\s*(?:€|&euro;)|€\s*\d{2,3}", h))
    bot = bool(re.search(r"captcha|datadome|px-captcha|cf-chl|access denied|robot", h, re.I))
    ld = h.count("application/ld+json")
    print(flush=True, end="")
    import json as _j
    offres=[]
    for blk in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', h, re.S|re.I):
        for m in re.finditer(r'"price"\s*:\s*"?([\d.]+)"?[^}]*?"availability"\s*:\s*"([^"]+)"|"availability"\s*:\s*"([^"]+)"[^}]*?"price"\s*:\s*"?([\d.]+)', blk):
            offres.append((m.group(1) or m.group(4), (m.group(2) or m.group(3)).rsplit("/",1)[-1]))
    print(nom, "OFFRES", offres[:4], "meta_price", re.findall(r'(?:itemprop="price"|product:price:amount)[^>]*content="([\d.,]+)"', h)[:3], flush=True)
    print(f"{nom:20} code={code} robots={ok_robots} taille={len(h)} prix={prix} jsonld={ld} antibot={bot} ps5={h.lower().count('ps5')}")
    time.sleep(2)
