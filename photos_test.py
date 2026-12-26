import re, socket, time, urllib.parse, urllib.request, urllib.robotparser
socket.setdefaulttimeout(15)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
Q = "lampe sablier projection"
SITES = {
 "dealabs_search": "https://www.dealabs.com/search?q={q}",
 "mydealz_search": "https://www.mydealz.de/search?q={q}",
 "hotukdeals_search": "https://www.hotukdeals.com/search?q={q}",
 "ebay_fr": "https://www.ebay.fr/sch/i.html?_nkw={q}",
 "aliexpress": "https://fr.aliexpress.com/w/wholesale-{qd}.html",
 "bing_images": "https://www.bing.com/images/search?q={q}",
 "ddg_html": "https://html.duckduckgo.com/html/?q={q}",
 "etsy": "https://www.etsy.com/fr/search?q={q}",
 "rakuten": "https://fr.shopping.rakuten.com/search/{qd}",
 "leboncoin": "https://www.leboncoin.fr/recherche?text={q}",
 "vinted_api": "https://www.vinted.fr/catalog?search_text={q}",
 "temu": "https://www.temu.com/search_result.html?search_key={q}",
 "wish": "https://www.wish.com/search/{qd}",
 "banggood": "https://www.banggood.com/search/{qd}.html",
 "cdiscount": "https://www.cdiscount.com/search/10/{qd}.html",
 "manomano": "https://www.manomano.fr/recherche/{qd}",
 "fnac_mp": "https://www.fnac.com/SearchResult/ResultList.aspx?Search={q}",
 "idealo": "https://www.idealo.fr/prechcat.html?q={q}",
 "openverse": "https://api.openverse.org/v1/images/?q={q}",
}
for nom, m in SITES.items():
    url = m.format(q=urllib.parse.quote(Q), qd=Q.replace(" ", "-"))
    p = urllib.parse.urlparse(url)
    rp = urllib.robotparser.RobotFileParser(f"{p.scheme}://{p.netloc}/robots.txt")
    try:
        rp.read(); rob = rp.can_fetch("*", url)
    except Exception as e:
        rob = "?"
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "fr-FR"}), timeout=20)
        h = r.read().decode("utf-8", "replace"); code = r.status
    except urllib.error.HTTPError as e:
        h, code = "", e.code
    except Exception as e:
        h, code = "", type(e).__name__
    imgs = len(re.findall(r'\.(?:jpe?g|webp|png)', h))
    print(f"{nom:18} code={code} robots={rob} taille={len(h)} images={imgs} sablier={h.lower().count('sablier')} vue3={h.count('data-vue3')}", flush=True)
    time.sleep(2)
