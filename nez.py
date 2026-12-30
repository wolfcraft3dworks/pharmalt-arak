import re, html
import gyujto as g
c = g.Client(2)
def get(u):
    try: d = c.get(u)
    except g.Refused as e: print("ELUTASÍTVA", u, e); return ""
    if d is None: print("NINCS", u); return ""
    for enc in ("utf-8", "iso-8859-2"):
        try: return d.decode(enc)
        except UnicodeDecodeError: pass
def around(t, pat, n=6, w=170):
    for m in list(re.finditer(pat, t, re.I))[:n]: print("   ~", re.sub(r"\s+", " ", t[max(0, m.start()-w):m.end()+w]))
def plain(t): return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", t))))
def robots(o):
    t = get(o + "/robots.txt"); print("ROBOTS", o, repr(t[:900])); return g.Robots(t)
print("=== aranyhajo, tocos")
import json
st = json.load(open("minta.json"))
for u in st:
    t = get(u); p = g.Page(t); print("##", u, p.title, len(p.products), {k: v[:60] for k, v in p.meta.items()})
    print("  ár:", g.read_price(p)); around(t, r"\d[\d\s.&nbsp;]*\s*Ft", 7); around(t, r"itemprop|ld\+json", 6, 100); around(t, "készlet|raktár", 4)
print("=== pirula")
o = "https://pirulapatika.hu"; r = robots(o)
for u in ("/sitemap.xml", "/termekek", "/210143349/adatlap", "/rss"):
    if not r.allows(o + u): print("TILOS", u); continue
    t = get(o + u); print("##", u, len(t)); 
    if u == "/sitemap.xml": print(t[:500], len(re.findall("<loc>", t)))
    elif u == "/termekek": print(sorted(set(re.findall(r'href="([^"]+)"', t)))[:120])
    elif u == "/rss": print(t[:900])
    else: p = g.Page(t); print(p.title, p.meta, len(p.products)); print(plain(t)[:2500]); around(t, r"\d\s*Ft", 5)
for o in ("https://onlinepatikam.hu", "https://www.gondviselespatika.hu"):
    print("===", o); r = robots(o); t = get(o + "/sitemap.xml") if r.allows(o + "/sitemap.xml") else ""; print("sitemap", t[:400], len(re.findall("<loc>", t)))
    h = get(o + "/"); print([(a, plain(b)) for a, b in re.findall(r'href="([^"]+)"[^>]*>(.*?)</a>', h, re.S) if re.search("felt|aszf|ászf|jogi|szállít|átvét|rólunk|segít", a + b, re.I)][:25])
for u in ("https://onlinepatikam.hu/vasarlasi-feltetelek-5", "https://onlinepatikam.hu/rolunk-51", "https://onlinepatikam.hu/gyakran-ismetelt-kerdesek-36"):
    t = plain(get(u)); print("##", u, len(t)); around(t, r"szerzői|robot|másol|adatbány|automatiz|írásbeli (?:engedély|hozzájár)|kereskedelmi cél|személyes(?:en)? átv|\b1\d{3} Budapest", 14, 220)
for u in ("https://onlinepatikam.hu/algopyrin-500-mg-filmtabletta-30x-14814", "https://www.gondviselespatika.hu/strepsils-citrom-izu-36db-14275"):
    t = get(u); p = g.Page(t); print("##", u, p.title, {k: v[:60] for k, v in p.meta.items()}, len(p.products), g.read_price(p), g.read_stock(p), g.page_facts(p)); around(t, r"\d\s*Ft", 3); around(t, "készlet|raktár", 4, 80)
