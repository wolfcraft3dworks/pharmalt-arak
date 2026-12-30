"""PharmAlt – heti árgyűjtő. Csak a Python alapkönyvtárát használja.

Végignézi a forrasok.json-ban bekapcsolt webpatikák nyilvános termékoldalait, és az arak.json-ba írja, melyik
gyógyszer hol, mennyiért kapható. Betartja a robots.txt szabályait, megnevezi magát, lassan kér, és ha egy oldal
elutasítja, aznap nem próbálkozik tovább.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

FOLDER = Path(__file__).parent
DELAY = float(os.environ.get("SZUNET", "2"))                  # másodperc két kérés között
MAX_REQUESTS = int(os.environ.get("KERES_LIMIT", "3500"))     # forrásonként és futásonként, kb. két óra
KEEP_DAYS = 15                                                # ennél régebben látott ár kikerül
RECHECK_DAYS = 30                                             # nem gyógyszer vagy ár nélküli oldalt ennyi naponta nézünk meg újra
MAX_BYTES = 20_000_000


class Refused(Exception):
    """Az oldal elutasította vagy lassításra kérte a gyűjtőt."""


# --------------------------------------------------------------------------- letöltés

def user_agent() -> str:
    repository = os.environ.get("GITHUB_REPOSITORY")
    contact = f" (+https://github.com/{repository})" if repository else ""
    return f"PharmAltArgyujto/1.0{contact}"


class Robots:
    """robots.txt: a leghosszabb illeszkedő szabály dönt, egyezésnél az engedély."""

    def __init__(self, text: str):
        self.rules: list[tuple[int, bool, re.Pattern]] = []
        agents: list[str] = []
        reading_agents = False
        for line in text.splitlines():
            key, _, value = line.split("#")[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                agents = [*agents, value.lower()] if reading_agents else [value.lower()]
                reading_agents = True
            elif key in ("allow", "disallow"):
                reading_agents = False
                if value and any(agent == "*" or agent in "pharmaltargyujto" for agent in agents):
                    pattern = "".join(".*" if ch == "*" else re.escape(ch) for ch in value.removesuffix("$"))
                    self.rules.append((len(value), key == "allow", re.compile(pattern + ("$" if value.endswith("$") else ""))))
            elif key:
                reading_agents = False

    def allows(self, url: str) -> bool:
        parts = urllib.parse.urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        matching = [(length, allowed) for length, allowed, pattern in self.rules if pattern.match(path)]
        return max(matching)[1] if matching else True


class Client:
    def __init__(self, delay: float = DELAY):
        self.delay, self.last = delay, 0.0
        self.count = 0

    def get(self, url: str) -> bytes | None:
        """Az oldal tartalma; None, ha az oldal nincs meg vagy átmenetileg nem elérhető."""
        time.sleep(max(0.0, self.last + self.delay - time.monotonic()))
        self.count += 1
        request = urllib.request.Request(url, headers={"User-Agent": user_agent(), "Accept-Language": "hu"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read(MAX_BYTES)
        except urllib.error.HTTPError as error:
            if error.code in (401, 403, 429, 503):
                raise Refused(f"HTTP {error.code}") from error
            return None
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            return None
        finally:
            self.last = time.monotonic()
        return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def sitemap_urls(client: Client, robots: Robots, url: str, depth: int = 0) -> list[str]:
    data = client.get(url) if robots.allows(url) else None
    if data is None or depth > 2:
        return []
    root = ElementTree.fromstring(data)
    # A <loc> közvetlenül a <url>/<sitemap> alatt van; a képek <image:loc> címei nem kellenek.
    found = [node.text.strip() for item in root for node in item if node.tag.endswith("}loc") and "image" not in node.tag and node.text]
    if root.tag.endswith("sitemapindex"):
        return [page for child in found for page in sitemap_urls(client, robots, child, depth + 1)]
    return found


# --------------------------------------------------------------------------- termékoldal

class Page(HTMLParser):
    """Egy termékoldal gépi adatai (meta, itemprop, schema.org) és látható szövege."""

    def __init__(self, html: str):
        super().__init__()
        self.meta: dict[str, str] = {}
        self.scripts: list[str] = []
        self.text: list[str] = []
        self.after_heading = 0
        self.headings: list[str] = []
        self._inside: list[str] = []
        self.feed(html)
        self.products = [item for script in self.scripts for item in _products(script)]
        # A termék neve; a betegtájékoztatóban további h1 címsorok is lehetnek.
        names = {str(product["name"]) for product in self.products if product.get("name")}
        self.title = names.pop() if len(names) == 1 else next(filter(None, self.headings), self.meta.get("og:title", ""))

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        name = values.get("property") or values.get("name") or values.get("itemprop")
        content = values.get("content") or values.get("href") if values.get("itemprop") else values.get("content")
        if name and content:
            self.meta.setdefault(name.lower().removeprefix("og:product:").removeprefix("product:"), content.strip())
        if tag in ("script", "style", "h1", "noscript"):
            if tag == "h1":
                self.headings.append("")
            self._inside.append("ld" if values.get("type") == "application/ld+json" else tag)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "h1", "noscript") and self._inside:
            self._inside.pop()

    def handle_data(self, data):
        inside = self._inside[-1] if self._inside else ""
        if inside == "ld":
            self.scripts.append(data)
        elif inside not in ("script", "style") and data.strip():
            self.text.append(data.strip())
            if inside == "h1":
                self.after_heading = len(self.text)
                self.headings[-1] = f"{self.headings[-1]} {data.strip()}".strip()


def _products(script: str) -> list[dict]:
    try:
        pending = [json.loads(script)]
    except ValueError:
        return []
    found = []
    while pending:
        item = pending.pop()
        if isinstance(item, list):
            pending += item
        elif isinstance(item, dict):
            if item.get("@type") == "Product":
                found.append(item)
            pending += [item[key] for key in ("@graph", "hasVariant") if key in item]
    return found


def _price(value) -> int | None:
    text = re.sub(r"[\s\u00a0]|Ft|HUF", "", str(value or ""))
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", text):                      # 3.990: ezres elválasztó, nem tizedes
        text = text.replace(".", "")
    if not re.fullmatch(r"\d+(?:[.,]\d{1,2})?", text):
        return None
    price = round(float(text.replace(",", ".")))
    return price if 50 <= price <= 5_000_000 else None


def _offers(product: dict) -> list[dict]:
    offers = product.get("offers") or []
    return [offer for offer in (offers if isinstance(offers, list) else [offers]) if isinstance(offer, dict)]


def read_price(page: Page) -> int | None:
    """Csak gépi adatból: a látható szövegben több ár is lehet (akciós, eredeti, ajánlott termék)."""
    if page.meta.get("price:currency", page.meta.get("pricecurrency", "HUF")).upper() != "HUF":
        return None
    prices = {_price(offer.get("price") or offer.get("lowPrice")
                     or next((p.get("price") for p in _as_list(offer.get("priceSpecification"))), None))
              for product in page.products for offer in _offers(product)} - {None}
    if len(prices) == 1:
        return prices.pop()
    return _price(page.meta.get("price:amount") or page.meta.get("price")) if not prices else None


def _as_list(value) -> list[dict]:
    return [item for item in (value if isinstance(value, list) else [value]) if isinstance(item, dict)]


def read_stock(page: Page) -> bool | None:
    """True: van, False: nincs, None: az oldal nem közli."""
    values = [offer.get("availability") for product in page.products for offer in _offers(product)]
    values.append(page.meta.get("availability"))
    for value in filter(None, values):
        key = re.sub(r"[^a-z]", "", str(value).lower().rsplit("/", 1)[-1])
        if key in ("instock", "limitedavailability", "instoreonly", "onlineonly"):
            return True
        if key in ("outofstock", "soldout", "discontinued", "oos"):
            return False
    # A terméknév utáni első jelzés a terméké, a későbbiek már az ajánlott termékeké.
    text = " ".join(page.text[page.after_heading:]).lower()
    signal = re.search(r"(nincs (?:raktáron|készleten)|raktárkészlet:?\s*nincs|nem (?:vásárolható|elérhető|rendelhető)\s*!|jelenleg nem (?:elérhető|rendelhető)|elfogyott)"
                       r"|hozzáadás a kosárhoz|azonnal szállítható|raktárkészlet:?\s*van|\b(?:raktáron|készleten)\b", text)
    return None if signal is None else signal[1] is None


NUMBER = r"OGYI-(TN|TE|T)-0*(\d+)\s*/\s*0*(\d+)"


def registration(text: str) -> str | None:
    """OGYI-T-24234 / 02 -> T24234/2: szóközök és vezető nullák nélkül összevethető."""
    match = re.search(NUMBER, text)
    return f"{match[1]}{match[2]}/{match[3]}" if match else None


def read_registration(page: Page) -> str | None:
    """Csak a címkézett szám a terméké: a betegtájékoztató más kiszerelések számát vagy tartományt is írhat."""
    labelled = re.search(r"(?:OGYI[ -]?(?:kód|szám|nyilvántartási szám)|Engedélyszám)\s*:?\s*(OGYI-T[EN]?-\d+\s*/\s*\d+)(?![\d-])",
                         " ".join(page.text), re.IGNORECASE)
    return registration(labelled[1]) if labelled else None


def page_facts(page: Page) -> list:
    """[név, a termék OGYI-száma, az oldalon szereplő készítménycsaládok, vonalkódok]: ebből letöltés nélkül is párosítható."""
    text = " ".join(page.text)
    eans = {str(product.get(key)) for product in page.products for key in ("gtin13", "gtin", "gtin8") if product.get(key)}
    eans |= set(re.findall(r"EAN\s*:?\s*(\d{13}|\d{8})\b", text))
    return [page.title[:200], read_registration(page), sorted({f"{kind}{number}" for kind, number, _pack in re.findall(NUMBER, text)}), sorted(eans)]


def read_page(html: str, url: str, source: dict) -> tuple[list, int | None, bool | None]:
    """(az oldal adatai, ár, készlet); a forrás saját mintái ott kellenek, ahol az oldal nem ad szabványos gépi adatot."""
    page = Page(html)
    facts = page_facts(page)
    facts[0] = facts[0].split(source.get("nev_vege") or "\n")[0].strip()
    code = re.search(source["kod_minta"], url) if "kod_minta" in source else None
    if code:
        facts[3] = [code[1]]
    if "ar_minta" in source:
        found = re.search(source["ar_minta"], html)
        return facts, _price(found[1]) if found else None, read_stock(page)
    return facts, read_price(page), read_stock(page)


# --------------------------------------------------------------------------- párosítás a gyógyszertörzzsel

def normalize(text: str) -> str:
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)).lower()
    text = re.sub(r"(?<=\d),(?=\d)", ".", re.sub(r"(?<=[^\W\d])-(?=[^\W\d])", "", text))
    text = re.sub(r"(?<!\d)\.|\.(?!\d)|[^\w.]|_", " ", text)
    text = re.sub(r"\b(\d{1,3}) 000\b", r"\g<1>000", text)
    return " ".join(re.sub(r"(?<=\d)(?=[a-z])", " ", text).split())


FORMS = ("tablett", "kapszula", "granulatum", "gel", "krem", "kenocs", "oldat", "szirup", "csepp", "spray", "por", "tapasz",
         "lakk", "kup", "szuszpenzio", "gumi", "emulzio", "pasztilla", "hab", "pezsgo", "rago")


def pack_title(title: str) -> str:
    """A terméknév összevethető alakja, a végén a kiszereléssel: „… 20x”, „… 1x20ml” -> „… 20 db”, „… 20 ml”."""
    name = re.sub(r"(?<= )(\d+(?:\.\d+)?) ?x$", r"\1 db", normalize(title))
    name = re.sub(r" (\d+(?:\.\d+)?) (?:darab|tabletta|kapszula|filmtabletta)$", r" \1 db", name)
    return re.sub(r" 1 ?x ?(?=\d+(?:\.\d+)? (?:ml|g|db)$)", " ", name)


def brand_words(name: str) -> set[str]:
    """A törzsben a márkanév nagybetűs: „NUROFEN EPERÍZŰ 20 mg/ml …”"""
    return {word for part in name.split() if part.isupper() and part[0].isalpha() for word in normalize(part).split()}


# Szavak, amelyeket a patikák a hivatalos név mellé írnak, és nem jelentenek más készítményt.
FILLER = {"mg", "g", "ml", "ne", "mcg", "belsoleges", "kulsoleges", "tablettak", "gyogyszer", "tasakban", "tasak", "x", "es", "alk", "alkalmazott"}


def pack_choices(title: str) -> tuple[str, set[str] | None]:
    """(név kiszerelés nélkül, lehetséges kiszerelések): „… 24x10 ml” 24 db vagy 240 ml; „… 1 doboz” ismeretlen: None."""
    name = normalize(title)
    if found := re.search(r" 1 doboz$", name):
        return name[:found.start()], None
    if found := re.search(r" (\d+(?:\.\d+)?) ?x ?(\d+(?:\.\d+)?) (ml|g|db)(?: tasak(?:ban)?)?$", name):
        count, size = float(found[1]), float(found[2])
        return name[:found.start()], {f"{count * size:g} {found[3]}"} | ({f"{count:g} db"} if found[3] != "db" else set())
    if found := re.search(r" (\d+(?:\.\d+)?) ?(x|db|ml|g|darab|tasak)(?: tasakban)?$", name):
        return name[:found.start()], {f"{float(found[1]):g} {found[2] if found[2] in ('ml', 'g') else 'db'}"}
    return name, set()


def _forms(name: str) -> set[str]:
    return {form for form in FORMS if (re.search(rf"\b{form}\b", name) if form in ("por", "gel", "hab", "kup") else form in name)}


def _numbers(name: str) -> list[float]:
    return sorted(float(number) for number in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", name))


class Register:
    """A torzs.json tételei: [TTT-kód, név, kiszerelés, egység, OGYI-szám, EAN, NEAK-ár]."""

    def __init__(self, rows: list[list]):
        self.by_registration: dict[str, list[str]] = {}
        self.by_ean: dict[str, list[str]] = {}
        self.by_name: dict[str, list[str]] = {}
        self.official = {row[0]: row[6] for row in rows}
        self.brands = set()
        self.families: dict[str, list[tuple]] = {}
        self.first_word: dict[str, list[tuple]] = {}
        same: dict[tuple, list[str]] = {}          # azonos név, kiszerelés és készítménycsalád: csak a csomagolás más
        for code, name, size, unit, number, ean, _price_huf in rows:
            if registration(number or ""):
                self.by_registration.setdefault(registration(number), []).append(code)
                self.families.setdefault(registration(number).split("/")[0], []).append(
                    (code, brand_words(name), normalize(name), f"{size:g} {unit}"))
            self.first_word.setdefault(normalize(name).split()[0], []).append((code, brand_words(name), normalize(name), f"{size:g} {unit}"))
            self.by_ean.setdefault(code, []).append(code)         # van patika, ahol a cím maga a TTT-kód
            if ean:
                self.by_ean.setdefault(ean, []).append(code)
            self.by_name.setdefault(f"{normalize(name)} {size:g} {unit}", []).append(code)
            self.brands.add(normalize(name).split()[0])
            family = (registration(number or "") or number or code).split("/")[0]
            same.setdefault((normalize(name), size, unit, family), []).append(code)
        self.same = {code: codes for codes in same.values() for code in codes}

    def may_be_medicine(self, url: str, code_pattern: str | None = None) -> bool:
        """A cím alapján előszűr, hogy ne kelljen minden kozmetikumot letölteni."""
        if code_pattern:
            code = re.search(code_pattern, url)
            return bool(code) and (code[1] in self.by_ean or code[1].startswith("0031"))
        words = normalize(urllib.parse.unquote(urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]).replace("-", " ").replace(".html", "")).split()
        if words and re.fullmatch(r"(?:cv)?\d{4,}|cv", words[0]):            # cikkszám a név előtt
            words = words[2 if words[0] == "cv" else 1:]
        # ben-u-ron a címben három szó, a törzsben egy
        return any("".join(words[:length]) in self.brands for length in range(1, 5))

    def find(self, page: Page) -> list[str]:
        return self.match(*page_facts(page))

    def match(self, title: str, number: str | None, families: list[str], eans: list[str]) -> list[str]:
        """TTT-kódok; több is lehet, ha a törzs azonos kiszerelést többféle csomagolással is tartalmaz."""
        name = pack_title(title)
        if number:
            if number in self.by_registration:
                return self.by_registration[number]
            # Új vagy régi csomagolás száma: csak ugyanabban a készítménycsaládban, névre kereshető.
            own = {code for code, *_ in self.families.get(number.split("/")[0], [])}
            return ([code for code in self.by_name.get(name, []) if code in own] or self._by_family(name, [number.split("/")[0]])
                    or [code for code in self._careful(title) if code in own])
        if len(eans) == 1 and eans[0] in self.by_ean:
            return self.by_ean[eans[0]]
        return self.by_name.get(name) or self._by_family(name, families) or self._careful(title)

    def _careful(self, title: str) -> list[str]:
        """Rövidített vagy másképp írt patikai név. Csak akkor párosít, ha a márkanév teljes, nincs benne ismeretlen szó,
        és a törzsben egyetlen gyógyszer felel meg neki."""
        name, packs = pack_choices(title)
        words = {word for word in name.split() if not re.fullmatch(r"[\d.]+", word)}
        if not words:
            return []
        pool = self.first_word.get(name.split()[0], [])
        numbers, matching = _numbers(name), []
        for code, brand, full, size in pool:
            full_words, strengths = set(full.split()), _numbers(full)
            if not brand <= words or words - full_words - FILLER or _forms(name) - _forms(full):
                continue
            if numbers and strengths and numbers != strengths:
                continue
            matching.append((code, full, size, strengths))
        if len({full for _code, full, _size, _strengths in matching}) != 1:
            return []                                    # több erősség vagy forma is lehet
        if packs is None:                                # „1 doboz”: csak ha egyetlen kiszerelése van
            return [code for code, *_ in matching] if len({size for _code, _full, size, _s in matching}) == 1 else []
        return [code for code, _full, size, _s in matching if size in packs]

    def _by_family(self, title: str, families: list[str]) -> list[str]:
        """A szám törzse adja a készítménycsaládot; a márkanév, a hatáserősség, a forma és a kiszerelés is egyezzen."""
        family = self.families.get(families[0], []) if len(families) == 1 else []
        known = {word for _code, brand, _name, _pack in family for word in brand}
        words = set(title.split())
        matching = [(code, name) for code, brand, name, pack in family
                    if title.endswith(f" {pack}") and brand == words & known and _forms(name) == _forms(title)
                    and _numbers(f"{name} {pack}") == _numbers(title)]
        return [code for code, _name in matching] if len({name for _code, name in matching}) == 1 else []


# --------------------------------------------------------------------------- egy forrás

EMPTY_REPORT = {"oldal": 0, "ár": 0, "ár nélküli oldal": 0, "gyanús ár": 0, "hiba": ""}


def collect(name: str, source: dict, register: Register, state: dict, today: str, client: Client,
            limit: int = MAX_REQUESTS) -> dict:
    """state[cím] = [utolsó megtekintés, TTT-kódok, ár, készlet, az oldal adatai]. Visszaadja az összesítést."""
    report = dict(EMPTY_REPORT)
    origin = source["oldal"].rstrip("/")
    for url, entry in list(state.items()):
        if len(entry) < 5:                       # régi bejegyzés az oldal adatai nélkül: újra kell nézni
            entry[0], entry[1] = (entry[0], entry[1]) if entry[1] else ("", [])
        else:
            entry[1] = register.match(*entry[4])
    try:
        data = client.get(f"{origin}/robots.txt")
        if data is None:
            report["hiba"] = "a robots.txt nem olvasható, ezért ma kimarad"
            return report
        robots = Robots(data.decode("utf-8", "replace"))
        pages = [url for url in sitemap_urls(client, robots, source["oldalterkep"])
                 if url.startswith(origin) and re.search(source["termek_minta"], url) and robots.allows(url)
                 and register.may_be_medicine(url, source.get("kod_minta"))]
        if not pages:
            report["hiba"] = "az oldaltérkép üres vagy nem olvasható"
            return report
        for url in state.keys() - set(pages):
            del state[url]
        recheck = (datetime.fromisoformat(today) - timedelta(days=RECHECK_DAYS)).date().isoformat()
        # Elöl a már ismert gyógyszerek (a legrégebben látott az első), utána az új oldalak.
        queue = sorted((url for url in dict.fromkeys(pages)
                        if url not in state or (state[url][1] and state[url][2]) or state[url][0] < recheck),
                       key=lambda url: (not state.get(url, ["", []])[1], state.get(url, [""])[0]))
        for url in queue[:max(0, limit - client.count)]:
            data = client.get(url)
            if data is None:
                continue
            report["oldal"] += 1
            facts, price, stock = read_page(data.decode("utf-8", "replace"), url, source)
            codes = register.match(*facts)
            if codes and price is None:
                report["ár nélküli oldal"] += 1
            official = next((register.official[code] for code in codes if register.official.get(code)), None)
            if price and official and not official / 6 <= price <= official * 6:
                report["gyanús ár"] += 1          # valószínűleg rossz párosítás vagy félreolvasott ár
                price = None
            state[url] = [today, codes, price, stock, facts]
    except Refused as error:
        report["hiba"] = f"az oldal elutasította a gyűjtőt ({error}), ma nem próbálkoztam tovább"
    except ElementTree.ParseError:
        report["hiba"] = "az oldaltérkép hibás"
    report["ár"] = sum(1 for _day, codes, price, *_ in state.values() if codes and price)
    return report


def build_prices(sources: dict, states: dict, today: str, register: Register) -> dict:
    """Az alkalmazások által letöltött fájl: TTT-kód -> [[forrás, ár, készlet, nap, cím], …], ár szerint."""
    oldest = (datetime.fromisoformat(today) - timedelta(days=KEEP_DAYS)).date().isoformat()
    prices: dict[str, list] = {}
    for name in sources:
        best: dict[str, list] = {}
        for url, (day, codes, price, stock, *_facts) in states.get(name, {}).items():
            if price and day >= oldest:
                offer = [name, price, None if stock is None else int(stock), day, url]
                for code in {twin for code in codes for twin in register.same.get(code, [code])}:   # patikánként egy ajánlat: elöl a kapható, azon belül az olcsóbb
                    if code not in best or _rank(offer) < _rank(best[code]):
                        best[code] = offer
        for code, offer in best.items():
            prices.setdefault(code, []).append(offer)
    return {
        "valtozat": 1, "keszult": today,
        "forrasok": {name: {key: source.get(key) for key in ("nev", "oldal", "atvetel", "megyek")} for name, source in sources.items()},
        "arak": {code: sorted(offers, key=_rank) for code, offers in sorted(prices.items())},
    }


def _rank(offer: list) -> tuple:
    return offer[2] == 0, offer[1]


def summary(reports: dict, prices: dict, register: Register) -> str:
    covered = prices["arak"].keys()
    unpriced = [code for code, price in register.official.items() if not price]
    lines = [f"# Árgyűjtés – {prices['keszult']}", "",
             f"- **{len(covered)}** gyógyszernek van patikai ára",
             f"- az ár nélküli {len(unpriced)} gyógyszerből **{sum(code in covered for code in unpriced)}** kapott árat", "",
             "| Forrás | Megnézett oldal | Árral párosított oldal | Ár nem olvasható | Gyanús ár | Hiba |", "|---|---|---|---|---|---|"]
    lines += [f"| {name} | {r['oldal']} | {r['ár']} | {r['ár nélküli oldal']} | {r['gyanús ár']} | {r['hiba'] or '–'} |"
              for name, r in reports.items()]
    return "\n".join(lines) + "\n"


def main(folder: Path = FOLDER, delay: float = DELAY, today: str | None = None) -> int:
    today = today or datetime.now(timezone.utc).date().isoformat()
    sources = {name: source for name, source in json.loads((folder / "forrasok.json").read_text("utf-8")).items()
               if source["bekapcsolva"]}
    register = Register(json.loads((folder / "torzs.json").read_text("utf-8")))
    state_file = folder / "allapot.json"
    states = json.loads(state_file.read_text("utf-8")) if state_file.exists() else {}
    states = {name: states.get(name, {}) for name in sources}       # kikapcsolt forrás adatai azonnal törlődnek

    def run(name: str) -> dict:
        try:
            return collect(name, sources[name], register, states[name], today, Client(delay))
        except Exception as error:                                   # egy patika hibája ne vigye el a többi árát
            print(f"{name}: {type(error).__name__}: {error}")
            return {**EMPTY_REPORT, "hiba": f"váratlan hiba ({type(error).__name__})"}

    with ThreadPoolExecutor(max(1, len(sources))) as pool:           # patikánként külön szál, mindegyik a saját tempójában
        reports = dict(zip(sources, pool.map(run, sources)))
    prices = build_prices(sources, states, today, register)
    text = summary(reports, prices, register)
    compact = {"ensure_ascii": False, "separators": (",", ":")}
    state_file.write_text(json.dumps(states, **compact), "utf-8")
    (folder / "arak.json").write_text(json.dumps(prices, **compact), "utf-8")
    (folder / "JELENTES.md").write_text(text, "utf-8")
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(text)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
