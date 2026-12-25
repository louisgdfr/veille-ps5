import re, time, socket, urllib.request, urllib.parse, urllib.robotparser
socket.setdefaulttimeout(15)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
Q = "ps5 digital"
SITES = {
 "boulanger": "https://www.boulanger.com/resultats?tr={q}",
 "fnac": "https://www.fnac.com/SearchResult/ResultList.aspx?Search={q}",
 "darty": "https://www.darty.com/nav/recherche?text={q}",
 "cdiscount": "https://www.cdiscount.com/search/10/{q}.html",
 "amazon": "https://www.amazon.fr/s?k={q}",
 "carrefour": "https://www.carrefour.fr/s?q={q}",
 "leclerc": "https://www.e.leclerc/recherche?q={q}",
 "auchan": "https://www.auchan.fr/recherche?text={q}",
 "micromania": "https://www.micromania.fr/recherche?q={q}",
 "ldlc": "https://www.ldlc.com/recherche/{q}/",
 "rueducommerce": "https://www.rueducommerce.fr/r/{q}.html",
 "cultura": "https://www.cultura.com/search/results?search_query={q}",
 "electrodepot": "https://www.electrodepot.fr/catalogsearch/result/?q={q}",
 "idealo": "https://www.idealo.fr/prechcat.html?q={q}",
 "ledenicheur": "https://ledenicheur.fr/search?search={q}",
 "google_shopping": "https://www.google.com/search?tbm=shop&q={q}",
 "rakuten": "https://fr.shopping.rakuten.com/search/{q}",
 "backmarket": "https://www.backmarket.fr/fr-fr/search?q={q}",
 "playstation_direct": "https://direct.playstation.com/fr-fr/buy-consoles/playstation5-digital-edition-console-slim",
 "joueclub": "https://www.joueclub.fr/recherche?q={q}",
 "king_jouet": "https://www.king-jouet.com/recherche.htm?q={q}",
 "smyths": "https://www.smythstoys.com/fr/fr-fr/search/?text={q}",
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
    print(f"{nom:20} code={code} robots={ok_robots} taille={len(h)} prix={prix} jsonld={ld} antibot={bot} ps5={h.lower().count('ps5')}")
    time.sleep(2)
