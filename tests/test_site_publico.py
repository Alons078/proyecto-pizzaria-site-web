"""Páginas públicas: Google, compartilhamento, 404, fotos leves e antispam."""
import os
import re
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from tests.base import AppTestCase, ROOT

PHOTO = "bb01f51edbe14e1f9c9c8416d29f907e.jpg"


class PublicSiteTest(AppTestCase):
    def test_every_page_in_sitemap_works_and_has_own_title(self):
        c = self.client()
        tree = ET.fromstring(c.get("/sitemap.xml").data)
        urls = [e.text for e in tree.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertGreater(len(urls), 5)
        titles = set()
        for url in urls:
            r = c.get(url.replace("http://localhost", ""))
            self.assertEqual(r.status_code, 200, url)
            self.assertIsNone(r.headers.get("X-Robots-Tag"), url)
            html = r.get_data(as_text=True)
            titles.add(re.search(r"<title>(.+?)</title>", html).group(1))
            self.assertRegex(html, r'<meta name="description" content=".{20,}">')
            image = re.search(r'property="og:image" content="http://localhost([^"]+)"', html).group(1)
            self.assertEqual(c.get(image).status_code, 200, image)
        self.assertEqual(len(titles), len(urls))

    def test_robots_keeps_menu_data_visible(self):
        text = self.client().get("/robots.txt").get_data(as_text=True)
        self.assertIn("Disallow: /admin", text)
        self.assertNotIn("/api", text)
        self.assertIn("/sitemap.xml", text)

    def test_private_pages_stay_out_of_google(self):
        for path in ("/carrinho", "/meus-pedidos", "/pedido/abc", "/admin/login", "/cozinha"):
            self.assertIn("noindex", self.client().get(path).headers.get("X-Robots-Tag", ""), path)

    def test_404(self):
        c = self.client()
        for path in ("/nao-existe", "/produto/999999", "/promocao/999999"):
            r = c.get(path)
            self.assertEqual(r.status_code, 404)
            self.assertIn("Ver o cardápio", r.get_data(as_text=True))
        self.assertFalse(c.get("/api/nao-existe").get_json()["ok"])

    def test_https_header_only_on_render(self):
        self.assertNotIn("Strict-Transport-Security", self.client().get("/").headers)
        with mock.patch.dict(os.environ, {"RENDER": "true"}):
            self.assertIn("Strict-Transport-Security", self.client().get("/").headers)

    def test_light_photo(self):
        c = self.client()
        r = c.get(f"/foto/640/{PHOTO}.webp")
        self.assertEqual((r.status_code, r.mimetype), (200, "image/webp"))
        self.assertLess(len(r.data), os.path.getsize(os.path.join(ROOT, "static", "uploads", PHOTO)))
        for bad in (f"/foto/641/{PHOTO}.webp", "/foto/640/nada.jpg.webp", "/foto/640/..%2Fapp.py.webp",
                    f"/foto/640/{PHOTO}.gif", "/foto/640/%2e%2e%5cdata.json.webp"):
            self.assertEqual(c.get(bad).status_code, 404, bad)

    def test_broken_photo_falls_back_to_original(self):
        path = os.path.join(self.app.UPLOAD_FOLDER, "quebrada.jpg")
        with open(path, "wb") as f:
            f.write(b"\xff\xd8\xff nada")
        self.assertEqual(self.client().get("/foto/640/quebrada.jpg.webp").status_code, 302)

    def test_whatsapp_number_gets_country_code(self):
        for saved, link in (("992556803", "5521992556803"), ("(21) 99255-6803", "5521992556803"),
                            ("5521992556803", "5521992556803"), ("", "")):
            self.assertEqual(self.app._whatsapp_number({"whatsapp_number": saved}), link)

    def test_analytics_off_without_code(self):
        self.assertNotIn("data-ga", self.client().get("/").get_data(as_text=True))
        with mock.patch.object(self.app, "GA_MEASUREMENT_ID", "G-TESTE123"):
            self.assertIn('data-ga="G-TESTE123"', self.client().get("/").get_data(as_text=True))
            self.assertNotIn("data-ga", self.client().get("/pedido/abc").get_data(as_text=True))


class ContactValidationTest(AppTestCase):
    def post(self, **extra):
        data, _, drink = self.pizza_and_drink()
        line = {"type": "item", "id": drink["id"], "sel": {}, "qty": 5, "pizza_count": 0}
        priced = self.app.price_line(line, data)
        line.update(unit_price=priced["price"], name=priced["name"])
        body = {"items": [line], "customer_name": "Ana", "customer_phone": "(21) 98888-7777",
                "delivery_type": "Retirada no local", "payment_method": "Dinheiro", **extra}
        return self.client().post("/api/pedidos", json=body).status_code

    def test_rules(self):
        self.open_store_with_shift()
        self.assertEqual(self.post(), 200)
        self.assertEqual(self.post(customer_phone="+55 21 98888-7777"), 200)
        self.assertEqual(self.post(customer_phone="98888-7777"), 200)
        for bad in ({"customer_name": "."}, {"customer_name": "http://spam.com"}, {"customer_phone": "123"},
                    {"customer_phone": "00000000000"}, {"website": "x"},
                    {"delivery_type": "Entrega (delivery)", "address": ""}):
            self.assertEqual(self.post(**bad), 400, bad)

    def test_same_phone_cannot_flood(self):
        self.open_store_with_shift()
        codes = [self.post() for _ in range(self.app.ORDERS_PER_PHONE + 1)]
        self.assertEqual(codes[-2:], [200, 429])


if __name__ == "__main__":
    unittest.main()
