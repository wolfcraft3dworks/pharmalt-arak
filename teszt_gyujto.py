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

    def test_several_numbers_without_label_are_not_guessed(self):
        page = g.Page("<h1>Algopyrin</h1><p>OGYI-T-24234/01 OGYI-T-24234/02</p>")
        self.assertIsNone(g.read_registration(page))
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

    def test_price_and_stock_from_meta(self):
        page = g.Page(meta_page("X", "5949.0", "oos"))
        self.assertEqual((g.read_price(page), g.read_stock(page)), (5949, False))

    def test_price_is_never_read_from_visible_text(self):
        self.assertIsNone(g.read_price(g.Page("<h1>X</h1><p>3 190 Ft</p>")))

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
                              ("https://x.hu/nivea-krem", False)):
            self.assertEqual(self.register.may_be_medicine(url), expected, url)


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
                                  "3": [["bolt", 1190, 0, "2027-01-01", self.origin + "/panalgorin-20"]]})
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

    def test_disabled_source_disappears(self):
        self.run_once("2027-01-01")
        self.sources(False)
        self.assertEqual(self.run_once("2027-01-02"), {})
        self.assertEqual(self.asked, [])

    def test_vanished_product_is_removed(self):
        self.run_once("2027-01-01")
        self.pages["/s1.xml.gz"] = self.pages["/s1.xml.gz"][:0] + gzip.compress(
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{self.origin}/algopyrin-20</loc></url></urlset>'.encode())
        self.assertEqual(list(self.run_once("2027-01-02")), ["1"])


if __name__ == "__main__":
    unittest.main()
