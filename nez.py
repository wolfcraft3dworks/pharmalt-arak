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


for o in ("https://onlinepatikam.hu", "https://www.gondviselespatika.hu"):
    t = get(o + "/vasarlasi-feltetelek-5"); i = t.find("barat_script"); print("KEZD", o, re.sub(r"\s+", " ", t[i-50:i+700]))
    for src in re.findall(r"""st\.src\s*=\s*["']([^"']+)""", t[i:i+1500]):
        src = "https:" + src if src.startswith("//") else src
        x = get(src); print("SCRIPT", src, len(x))
        x = x.encode().decode("unicode_escape", "ignore").encode("latin-1", "ignore").decode("utf-8", "ignore") if "\\u00" in x else x
        q = plain(x); print(len(q), q[:300]); around(q, r"szerzői|robot|másol|adatbány|automatiz|írásbeli (?:engedély|hozzájár|bele)|kereskedelmi cél|felhasznál(?:ása|ni)? (?:csak|kizár|tilos)|tilos", 16, 260); around(q, r"személyes(?:en)? átv", 5, 200)
