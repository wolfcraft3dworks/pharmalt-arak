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

import json
st = json.load(open("minta.json"))
t = get(st[0]); i = t.find("<h1"); print("ARANYHAJO", len(t)); print(re.sub(r"\s+", " ", t[i-200:i+3500])); around(t, r"kosár|\bár\b|\bHUF|,-|price", 14, 120)
t = get(st[2]); m = re.search(r'(?s)<script type="application/ld\+json">.*?</script>', t); print("TOCOS", m.group(0)[:2500])
t = get("https://onlinepatikam.hu/vasarlasi-feltetelek-5"); i = t.rfind("Általános szerződési feltételek</"); print("OPATIKAM"); [print(re.sub(r"\s+", " ", t[m.end():m.end()+500])) for m in re.finditer(r"<h1", t)]; around(t, r"<iframe|<embed|\.pdf|<object", 6)
o = "https://www.gondviselespatika.hu"; t = get(o + "/sitemap.xml"); print("GOND", [u for u in re.findall(r"<loc>(.*?)</loc>", t) if re.search("felt|aszf|szallit|adatv|atvet|rolunk|garancia|jogi|vasarl", u)])
for p in ("/garancia", "/vasarlasi-feltetelek-5"):
    t = plain(get(o + p)); print("##", p, len(t)); around(t, r"szerzői|robot|másol|adatbány|automatiz|írásbeli (?:engedély|hozzájár)|személyes(?:en)? átv", 8, 220)
t = get("https://pirulapatika.hu/sitemap.xml"); urls = re.findall(r"<loc>(.*?)</loc>", t); print("PIRULA", len(urls), [u for u in urls if "adatlap" in u][:8], len([u for u in urls if "adatlap" in u]), re.findall("<lastmod>.*?</lastmod>", t)[:3])
kodok = json.load(open("kodok.json"))
for code, others in kodok:
    u = f"https://pirulapatika.hu/{code}/adatlap"
    if u not in urls and u.replace("https","http") not in urls: print("nincs a térképen", code); continue
    t = get(u); print(code, re.findall(r'<meta property="og:title" content="([^"]*)"', t)[:1] or re.findall("<title>(.*?)</title>", t), re.findall(r"font-size: 30px[^>]*>([^<]*)<", t), others); 
