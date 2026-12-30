import gzip
import http.server
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

import gyujto as g

ROWS = [["1", "ALGOPYRIN 500 mg filmtabletta", 20, "db", "OGYI-T-24234/02", None, None],
        ["2", "ALGOPYRIN 500 mg filmtabletta", 30, "db", "OGYI-T-24234/03", None, None],
        ["3", "PANALGORIN 500 mg tabletta", 20, "db", "OGYI-T-04536/02", None, None],
        ["4", "PANALGORIN 500 mg tabletta", 20, "db", "OGYI-T-04536/11", None, None],
        ["5", "BEN-U-RON 500 mg tabletta", 30, "db", "OGYI-T-01234/01", "4015630064977", 1071]]


def shop_page(title, price, number="", stock="Raktáron", extra=""):
    data = json.dumps({"@context": "https://schema.org", "@type": "Product", "name": title,
                       "offers": {"@type": "Offer", "priceCurrency": "HUF", "price": str(price)}})
    return (f'<html><head><meta property="og:title" content="{title} - Bolt"><script type="application/ld+json">{data}</script></head>'
            f"<body><h1>{title}</h1><p>OGYI kód</p><p>{number}</p><p>{price} Ft</p><p>9 999 Ft</p><p>{stock}</p>{extra}</body></html>")


def meta_page(title, price, stock="instock"):
    return (f'<html><head><meta property="og:title" content="{title}"><meta property="product:price:amount" content="{price}">'
            f'<meta property="product:price:currency" content="HUF"><meta property="product:availability" content="{stock}"></head>'
            f"<body><h1>{title}</h1><p>Internetes ár</p></body></html>")


class PageTests(unittest.TestCase):
    def setUp(self):
        self.register = g.Register(ROWS)

    def test_registration_number_decides_and_ignores_the_leaflet(self):
        page = g.Page(shop_page("Algopyrin Neo 20x", 3190, "OGYI-T-24234 / 02", extra="<p>OGYI-T-24234/01 10x, OGYI-T-24234/03 30x</p>"))
        self.assertEqual((self.register.find(page), g.read_price(page), g.read_stock(page)), (["1"], 3190, True))

    def test_other_labels_of_the_registration_number(self):
        page = g.Page("<h1>X</h1><b>Engedélyszám</b><i>OGYI-T-24234/03</i><p>OGYI-T-24234/02</p>")
        self.assertEqual(g.read_registration(page), "T24234/3")

    def test_several_numbers_without_label_are_not_guessed(self):
        page = g.Page("<h1>Algopyrin</h1><p>OGYI-T-24234/01 OGYI-T-24234/02</p>")
        self.assertIsNone(g.read_registration(page))
        self.assertEqual(self.register.find(page), [])

    def test_unknown_pack_number_of_a_known_family_falls_back_to_the_name(self):
        page = g.Page(shop_page("Algopyrin 500 mg filmtabletta 20 db", 3190, "OGYI-T-24234/77"))
        self.assertEqual(self.register.find(page), ["1"])
        page = g.Page(shop_page("Panalgorin 500 mg tabletta 20 db", 3190, "OGYI-T-24234/77"))
        self.assertEqual(self.register.find(page), [])

    def test_unknown_registration_number_is_not_matched_by_name(self):
        page = g.Page(shop_page("Algopyrin 500 mg filmtabletta 20 db", 3190, "OGYI-T-99999/01"))
        self.assertEqual(self.register.find(page), [])

    def test_exact_name_and_pack(self):
        for title, codes in (("Algopyrin 500 mg filmtabletta 30 db", ["2"]), ("Panalgorin 500mg tabletta 20x", ["3", "4"]),
                             ("Ben-u-ron 500 mg tabletta 30 db", ["5"]), ("Algopyrin 500 mg filmtabletta", []),
                             ("Algopyrin 500 mg filmtabletta 40 db", []), ("Algopyrin Trio tabletta 20 db", [])):
            with self.subTest(title=title):
                self.assertEqual(self.register.find(g.Page(meta_page(title, 5949.0))), codes)

    def test_only_the_product_name_counts_as_title(self):
        page = g.Page(meta_page("Algopyrin 500 mg filmtabletta 30 db", 5949) + "<h1>Mit tartalmaz a csomagolás?</h1>")
        self.assertEqual(self.register.find(page), ["2"])
        data = json.dumps({"@type": "Product", "name": "Algopyrin 500 mg filmtabletta 30 db"})
        self.assertEqual(self.register.find(g.Page(f'<h1>BENU</h1><script type="application/ld+json">{data}</script>')), ["2"])

    def test_number_range_or_other_pack_in_the_leaflet_never_decides(self):
        for leaflet in ("OGYI-T-24234/02-03", "OGYI-T-24234/02"):
            with self.subTest(leaflet=leaflet):
                page = g.Page(meta_page("Algopyrin fájdalomcsillapító 500mg filmtabletta 30x", 5949) + f"<p>{leaflet}</p>")
                self.assertEqual(self.register.find(page), ["2"])

    def test_family_number_with_pack_strength_form_and_brand(self):
        register = g.Register([
            ["1", "KETODEX 25 mg filmtabletta", 10, "db", "OGYI-T-08884/01", None, None],
            ["2", "KETODEX 25 mg filmtabletta", 10, "db", "OGYI-T-08884/25", None, None],
            ["3", "KETODEX 25 mg granulátum belsőleges oldathoz", 10, "db", "OGYI-T-08884/17", None, None],
            ["4", "FLECTOR 10 mg/g gél", 100, "g", "OGYI-T-05033/02", None, None],
            ["5", "FLECTOR EXTRA 10 mg/g gél", 100, "g", "OGYI-T-05033/12", None, None],
            ["6", "KALOBA szirup", 100, "ml", "OGYI-TN-01/09", None, None],
            ["7", "NUROFEN EPERÍZŰ 20 mg/ml belsőleges szuszpenzió", 100, "ml", "OGYI-T-06793/50", None, None],
            ["8", "NUROFEN NARANCSÍZŰ 20 mg/ml belsőleges szuszpenzió", 100, "ml", "OGYI-T-06793/51", None, None],
            ["9", "LECROLYN 40 mg/ml oldatos szemcsepp", 10, "ml", "OGYI-T-23368/04", None, None],
            ["10", "METEOSPASMYL lágy kapszula", 30, "db", "OGYI-T-04539/03", None, None]])
        for title, leaflet, codes in (
                ("Ketodex 25 mg fájdalomcsillapító filmtabletta 10x", "OGYI-T-8884/01-05 OGYI-T-8884/24-28", ["1", "2"]),
                ("Ketodex 25 mg fájdalomcsillapító filmtabletta 20x", "OGYI-T-8884/01-05", []),
                ("Ketodex 50 mg fájdalomcsillapító filmtabletta 10x", "OGYI-T-8884/01-05", []),
                ("Ketodex fájdalomcsillapító filmtabletta 10x", "OGYI-T-8884/01-05", []),
                ("Flector Extra 10mg/g fájdalomcsillapító gél 100g", "OGYI-T-5033/11-12", ["5"]),
                ("Flector 10mg/g fájdalomcsillapító gél 100g", "OGYI-T-5033/02", ["4"]),
                ("Kaloba gyógynövényes szirup 100ml", "OGYI-TN-1/9", ["6"]),
                ("Nurofen 20 mg/ml belsőleges szuszpenzió 100ml", "OGYI-T-6793/50", []),
                ("Nurofen eperízű 20 mg/ml szuszpenzió 100ml", "OGYI-T-6793/50", ["7"]),
                ("Lecrolyn 40mg/ml oldatos szemcsepp 1x10ml", "OGYI-T-23368/04", ["9"]),
                ("Meteospasmyl kapszula 30x", "OGYI-T-4539/01-03", ["10"]),
                ("Meteospasmyl kapszula 30x", "", ["10"]),
                ("Meteospasmyl kapszula 20x", "", [])):
            with self.subTest(title=title, leaflet=leaflet):
                self.assertEqual(register.find(g.Page(meta_page(title, 5949) + f"<p>{leaflet}</p>")), codes)

    def test_careful_match_when_the_shop_shortens_the_name(self):
        register = g.Register([
            ["1", "MALTOFER 10 mg/ml szirup", 150, "ml", "OGYI-T-05718/04", None, None],
            ["2", "MALTOFER 50 mg/ml belsőleges oldatos cseppek", 30, "ml", "OGYI-T-05718/03", None, None],
            ["3", "NOVORUFEN 400 mg belsőleges szuszpenzió tasakban", 240, "ml", "OGYI-T-01000/01", None, None],
            ["4", "NOVORUFEN 100 mg belsőleges szuszpenzió tasakban", 100, "ml", "OGYI-T-01000/02", None, None],
            ["5", "MAGNOSOLV granulátum", 50, "db", "OGYI-T-05334/04", None, None],
            ["6", "CANESTEN KOMBI 200 mg hüvelytabletta és krém", 3, "db", "OGYI-T-08110/11", None, None],
            ["7", "PARAMAX RAPID 500 mg tabletta", 20, "db", "OGYI-T-02000/01", None, None],
            ["8", "PARAMAX RAPID 1000 mg tabletta", 20, "db", "OGYI-T-02000/02", None, None],
            ["9", "DAEDALON végbélkúp", 10, "db", "OGYI-T-03208/01", None, None],
            ["10", "SUPRADYN filmtabletta", 30, "db", "OGYI-T-04000/01", None, None],
            ["11", "ADVIL ULTRA FORTE lágy kapszula", 20, "db", "OGYI-T-08476/07", None, None],
            ["12", "FERRETAB FORTE PLUSZ C 202,8 mg/0,8 mg/100 mg kemény kapszula", 30, "db", "OGYI-T-23259/01", None, None]])
        for title, codes in (
                ("Maltofer szirup 150 ml", ["1"]), ("Novorufen 400 mg belsőleges szuszpenzió 24x10ml", ["3"]),
                ("Magnosolv granulátum 50x6,1g", ["5"]), ("CANESTEN KOMBI 200 mg hüvelytabletta és krém 1 doboz", ["6"]),
                ("Paramax Rapid tabletta 20x", []),                       # kétféle erősség is lehetne
                ("DAEDALON KID 12,5 mg/5 ml belsőleges oldat 10 tasak", []), ("Daedalon végbélkúp gyermekeknek 10 db", []),
                ("Supradyn Energia 50+ filmtabletta 30 db", []), ("Supradyn Energia filmtabletta 30 db", []),
                ("Advil Ultra Forte 400 mg lágy kapszula 20x", ["11"]), ("Advil Ultra Forte lágy kapszula 30x", []),
                ("Magnosolv Sport granulátum 50x", []), ("Maltofer szirup 100 ml", []),
                ("Ferretab Forte Plusz C 202,8mg/0,8mg/100mg kapszula 30x", ["12"])):
            with self.subTest(title=title):
                self.assertEqual(register.find(g.Page(meta_page(title, 4490))), codes)

    def test_thousands_written_together_or_apart(self):
        register = g.Register([["1", "VIGANTOL 20 000 NE/ml cseppek", 10, "ml", "OGYI-T-06311/01", None, None]])
        self.assertEqual(register.find(g.Page(meta_page("Vigantol 20000 NE/ml cseppek 10ml", 1999))), ["1"])

    def test_stock_from_the_cart_area(self):
        for text, stock in (("hozzáadás a kosárhoz", True), ("Azonnal szállítható kizárólag Budapestre", True), ("Raktárkészlet: VAN", True), ("Raktárkészlet: NINCS", False), ("Nincs raktáron", False), ("Nem vásárolható!", False), ("", None)):
            page = g.Page(f"<p>Raktáron</p><h1>X</h1><p>{text}</p><p>Ajánlott</p>" + ("<p>Nincs raktáron</p>" if text else ""))
            with self.subTest(text=text):
                self.assertIs(g.read_stock(page), stock)

    def test_price_and_stock_from_meta(self):
        page = g.Page(meta_page("X", "5949.0", "oos"))
        self.assertEqual((g.read_price(page), g.read_stock(page)), (5949, False))

    def test_price_is_never_read_from_visible_text(self):
        self.assertIsNone(g.read_price(g.Page("<h1>X</h1><p>3 190 Ft</p>")))

    def test_price_with_dot_as_thousands_separator(self):
        data = json.dumps({"@type": "Product", "name": "X", "offers": {"@type": "AggregateOffer", "lowPrice": "3.990", "highPrice": "3.990"}})
        self.assertEqual(g.read_price(g.Page(f'<script type="application/ld+json">{data}</script>')), 3990)
        self.assertEqual([g._price(value) for value in ("12.345.678", "1.190 Ft", "990.50", "99.5")], [None, 1190, 990, 100])

    def test_pattern_and_code_of_a_source_without_machine_data(self):
        source = {"ar_minta": r"font-size: 30px[^>]*>\s*([\d.]+)\s*Ft", "kod_minta": r"/(\d+)/adatlap$", "nev_vege": " Adatlap / Bolt"}
        html = ('<title>ALGOPYRIN 20X Adatlap / Bolt</title><h1></h1><meta property="og:title" content="ALGOPYRIN 20X Adatlap / Bolt">'
                '<span style="font-size: 30px; x">3.360 Ft</span><span class="ar">2.190 Ft</span>')
        facts, price, _stock = g.read_page(html, "https://x.hu/2/adatlap", source)
        self.assertEqual((facts[0], price, self.register.match(*facts)), ("ALGOPYRIN 20X", 3360, ["2"]))
        self.assertIsNone(g.read_page("<h1>X</h1><b>990 Ft</b>", "https://x.hu/2/adatlap", source)[1])
        for url, wanted in (("https://x.hu/2/adatlap", True), ("https://x.hu/0031002324764/adatlap", True), ("https://x.hu/8880000150521/adatlap", False)):
            self.assertEqual(self.register.may_be_medicine(url, source["kod_minta"]), wanted)

    def test_different_variant_prices_are_not_guessed(self):
        data = json.dumps({"@type": "ProductGroup", "hasVariant": [
            {"@type": "Product", "offers": {"priceSpecification": [{"price": p}]}} for p in (100, 200)]})
        self.assertIsNone(g.read_price(g.Page(f'<script type="application/ld+json">{data}</script>')))

    def test_robots_longest_rule_wins(self):
        robots = g.Robots("User-agent: Googlebot\nDisallow: /\n\nUser-agent: *\nAllow: /\nDisallow: /cart/\nDisallow: /shop_ajax/*\nDisallow: /*?*ls=*")
        for path, allowed in (("/products/a", True), ("/cart/1", False), ("/shop_ajax/x", False), ("/a?b&ls=1", False)):
            self.assertEqual(robots.allows("https://x.hu" + path), allowed, path)

    def test_prefilter_by_address(self):
        for url, expected in (("https://x.hu/products/algopyrin-500-mg", True), ("https://x.hu/ben-u-ron-500mg.html", True),
                              ("https://x.hu/nivea-krem", False),
                              ("https://x.hu/cv67556-algopyrin-500-mg", True), ("https://x.hu/adatlap/algopyrin-500-mg--20x/", True)):
            self.assertEqual(self.register.may_be_medicine(url), expected, url)


class SameProductTests(unittest.TestCase):
    def test_all_packagings_of_the_same_medicine_share_the_offers(self):
        register = g.Register(ROWS)
        sources = {name: {"nev": name, "oldal": "", "atvetel": "", "megyek": ["Pest"] if name == "a" else None} for name in "ab"}
        states = {"a": {"u1": ["2027-01-01", ["3"], 1190, True]}, "b": {"u2": ["2027-01-01", ["4"], 749, True]}}
        prices = g.build_prices(sources, states, "2027-01-01", register)["arak"]
        self.assertEqual(prices["3"], [["b", 749, 1, "2027-01-01", "u2"], ["a", 1190, 1, "2027-01-01", "u1"]])
        self.assertEqual(prices["3"], prices["4"])
        self.assertEqual(len(prices), 2)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.pages, self.asked, self.refuse = {}, [], False
        test = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.asked.append(self.path)
                body = test.pages.get(self.path)
                self.send_response(403 if test.refuse and "algo" in self.path else 200 if body is not None else 404)
                self.end_headers()
                self.wfile.write(body.encode() if isinstance(body, str) else body or b"")

            def log_message(self, *_args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "torzs.json").write_text(json.dumps(ROWS), "utf-8")
        self.sources(True)
        urls = "".join(f"<url><loc>{self.origin}{p}</loc></url>" for p in ("/algopyrin-20", "/panalgorin-20", "/ben-u-ron", "/nivea", "/tiltott/algopyrin"))
        ns = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
        self.pages.update({
            "/robots.txt": "User-agent: *\nDisallow: /tiltott/",
            "/sitemap.xml": f"<sitemapindex {ns}><sitemap><loc>{self.origin}/s1.xml.gz</loc></sitemap></sitemapindex>",
            "/s1.xml.gz": gzip.compress(f"<urlset {ns}>{urls}</urlset>".encode()),
            "/algopyrin-20": shop_page("Algopyrin", 3190, "OGYI-T-24234/02"),
            "/panalgorin-20": shop_page("Panalgorin", 1190, "OGYI-T-04536/02", stock="Nincs raktáron"),
            "/ben-u-ron": shop_page("Ben-u-ron", 99000, "OGYI-T-01234/01")})

    def sources(self, enabled):
        (self.folder / "forrasok.json").write_text(json.dumps({"bolt": {
            "bekapcsolva": enabled, "nev": "Bolt", "oldal": self.origin + "/", "oldalterkep": self.origin + "/sitemap.xml",
            "termek_minta": "", "atvetel": "Budapest"}}), "utf-8")

    def run_once(self, day):
        self.asked.clear()
        summary_file, os.environ["GITHUB_STEP_SUMMARY"] = os.environ.pop("GITHUB_STEP_SUMMARY", None), ""
        try:
            g.main(self.folder, delay=0, today=day)
        finally:
            os.environ.pop("GITHUB_STEP_SUMMARY")
            if summary_file:
                os.environ["GITHUB_STEP_SUMMARY"] = summary_file
        return json.loads((self.folder / "arak.json").read_text("utf-8"))["arak"]

    def test_full_run(self):
        prices = self.run_once("2027-01-01")
        self.assertEqual(prices, {"1": [["bolt", 3190, 1, "2027-01-01", self.origin + "/algopyrin-20"]],
                                  "3": [["bolt", 1190, 0, "2027-01-01", self.origin + "/panalgorin-20"]],
                                  "4": [["bolt", 1190, 0, "2027-01-01", self.origin + "/panalgorin-20"]]})
        self.assertNotIn("/nivea", self.asked)
        self.assertNotIn("/tiltott/algopyrin", self.asked)
        self.assertIn("| bolt | 3 | 2 | 0 | 1 | – |", (self.folder / "JELENTES.md").read_text("utf-8"))

    def test_refusal_stops_and_keeps_recent_prices_only(self):
        self.run_once("2027-01-01")
        self.refuse = True
        self.assertIn("1", self.run_once("2027-01-05"))
        self.assertEqual(sum("algo" in path or "ben" in path for path in self.asked), 1)
        self.assertIn("elutasította", (self.folder / "JELENTES.md").read_text("utf-8"))
        self.assertNotIn("1", self.run_once("2027-01-20"))

    def test_a_broken_source_does_not_stop_the_others(self):
        sources = json.loads((self.folder / "forrasok.json").read_text("utf-8"))
        broken = {**sources["bolt"], "oldal": "http://127.0.0.1:1/", "oldalterkep": "http://127.0.0.1:1/s"}
        invalid = {**sources["bolt"], "termek_minta": "("}
        (self.folder / "forrasok.json").write_text(json.dumps({"rossz": broken, "hibas": invalid, **sources}), "utf-8")
        self.assertEqual(sorted(self.run_once("2027-01-01")), ["1", "3", "4"])
        self.assertIn("váratlan hiba", (self.folder / "JELENTES.md").read_text("utf-8"))

    def test_disabled_source_disappears(self):
        self.run_once("2027-01-01")
        self.sources(False)
        self.assertEqual(self.run_once("2027-01-02"), {})
        self.assertEqual(self.asked, [])

    def test_stored_page_facts_are_matched_again_without_download(self):
        self.pages["/panalgorin-20"] = meta_page("Panalgorin új név 20 db", 1190)
        self.assertEqual(list(self.run_once("2027-01-01")), ["1"])
        rows = [*ROWS, ["6", "PANALGORIN ÚJ NÉV", 20, "db", "OGYI-T-01111/01", None, None]]
        (self.folder / "torzs.json").write_text(json.dumps(rows), "utf-8")
        self.pages["/panalgorin-20"] = None                              # most nem elérhető
        self.assertEqual(list(self.run_once("2027-01-02")), ["1", "6"])

    def test_page_without_price_is_rechecked_monthly(self):
        self.pages["/panalgorin-20"] = "<h1>Panalgorin</h1><p>OGYI kód</p><p>OGYI-T-04536/02</p>"
        self.run_once("2027-01-01")
        self.run_once("2027-01-08")
        self.assertIn("/algopyrin-20", self.asked)
        self.assertNotIn("/panalgorin-20", self.asked)
        self.run_once("2027-02-05")
        self.assertIn("/panalgorin-20", self.asked)

    def test_vanished_product_is_removed(self):
        self.run_once("2027-01-01")
        self.pages["/s1.xml.gz"] = self.pages["/s1.xml.gz"][:0] + gzip.compress(
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{self.origin}/algopyrin-20</loc></url></urlset>'.encode())
        self.assertEqual(list(self.run_once("2027-01-02")), ["1"])


if __name__ == "__main__":
    unittest.main()
