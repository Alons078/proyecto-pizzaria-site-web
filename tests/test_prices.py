"""Preços e nomes calculados pelo servidor (price_line / create_order).

PRICE_ENFORCE=1 só é ligado DENTRO destas provas, no processo de teste;
em produção a variável continua desligada até o dono decidir."""
import os
import unittest

import print_format
from tests.base import AppTestCase

BORDA = {"id": "b1", "name": "Cheddar", "price": 8}


class PriceTestCase(AppTestCase):
    def setUp(self):
        super().setUp()
        admin = self.open_store_with_shift()
        data = self.menu(admin)
        data["store"]["bordas"] = [BORDA]
        self.assertEqual(self.save_menu(data, admin).status_code, 200)
        self.data = self.db.load_data(include_sales=False)
        self.sizes = self.data["pizza_sizes"]          # Broto 25cm 20 / Média 30 / Grande 40 / Família 45cm 50
        self.familia = self.sizes[-1]

    def order(self, lines, **extra):
        body = {"items": lines, "customer_name": "Cliente Teste", "customer_phone": "21999990000",
                "delivery_type": "Retirada", "payment_method": "Pix", **extra}
        return self.client().post("/api/pedidos", json=body)

    def saved(self, response):
        self.assertEqual(response.status_code, 200, response.get_json())
        return self.db.get_order_by_token(response.get_json()["track_token"])

    def pizza_line(self, item_id=1, qty=1, unit_price=None, name=None, borda=None, split=None):
        sel = {"size_id": self.familia["id"], "split_ids": split, "borda_id": borda}
        line = {"type": "item", "id": item_id, "sel": sel, "qty": qty, "pizza_count": 1}
        priced = self.app.price_line(line, self.data)
        line["unit_price"] = priced["price"] if unit_price is None else unit_price
        line["name"] = priced["name"] if name is None else name
        return line


class ServerNamesTest(PriceTestCase):
    """Os nomes têm de sair IGUAIS aos do navegador (produto.js / promocao.js),
    porque print_format.py lê esse texto para montar o ticket."""

    def name(self, line):
        return self.app.price_line(line, self.data)["name"]

    def test_item_size_and_borda(self):
        line = {"type": "item", "id": 1, "sel": {"size_id": self.familia["id"], "borda_id": "b1"}}
        self.assertEqual(self.name(line), "Pizza Marguerita (Família 45cm) + Borda de Cheddar")

    def test_split_two_and_three_flavors(self):
        two = {"type": "item", "id": 1, "sel": {"size_id": self.familia["id"], "split_ids": [1, 2]}}
        self.assertEqual(self.name(two), "Meia Pizza Marguerita / Meia Pizza Calabresa (Família 45cm)")
        three = {"type": "item", "id": 1, "sel": {"size_id": self.familia["id"], "split_ids": [1, 2, 10]}}
        self.assertEqual(self.name(three),
                         "1/3 Pizza Marguerita + 1/3 Pizza Calabresa + 1/3 Pizza Mussarela (Família 45cm)")
        same = {"type": "item", "id": 1, "sel": {"size_id": self.familia["id"], "split_ids": [1, 1]}}
        self.assertEqual(self.name(same), "Pizza Marguerita (Família 45cm)")

    def test_drink_has_no_size(self):
        self.assertEqual(self.name({"type": "item", "id": 7, "sel": {}}), "Guarana Antarctica")

    def test_promotion(self):
        line = {"type": "promotion", "id": 1, "sel": {"slots": [
            {"ids": [1, 2], "borda_id": "b1"}, {"ids": [10], "borda_id": None}]}}
        priced = self.app.price_line(line, self.data)
        self.assertEqual(priced["name"], "Promoção de 2 pizzas (Pizza 1: Meia Pizza Marguerita / Meia Pizza Calabresa"
                                         " + Borda de Cheddar | Pizza 2: Pizza Mussarela)")
        self.assertEqual(priced["price"], 50 + 5 + 8)   # preço + promo_extra da Calabresa + borda
        self.assertEqual(priced["pizza_count"], 2)

    def test_ticket_reads_server_name(self):
        line = {"type": "item", "id": 1, "sel": {"size_id": self.familia["id"], "split_ids": [1, 2], "borda_id": "b1"}}
        item = print_format.formatar_item({"name": self.name(line), "qty": 1, "unit_price": 1, "pizza_count": 1})
        self.assertEqual(item["name"], "Pizza Meia / Meia (Família)")
        self.assertEqual(item["sabores"], ["PIZZA MARGUERITA", "PIZZA CALABRESA"])
        self.assertEqual(item["borda"], "CHEDDAR")


class ObserveModeTest(PriceTestCase):
    def test_cheap_price_is_kept_but_flagged(self):
        """Reproduz o bypass: 4 pizzas Família por R$ 30,03."""
        lines = [self.pizza_line(qty=3, unit_price=0.01), self.pizza_line(qty=1, unit_price=30)]
        order = self.saved(self.order(lines))
        self.assertEqual(order["total"], 30.03)              # observação: vale o navegador...
        self.assertEqual(order["price_alert"], "diff")       # ...mas a cozinha é avisada
        real = self.app.price_line(lines[0], self.data)["price"]
        self.assertEqual(order["server_total"], round(real * 4, 2))

    def test_correct_order_has_no_alert(self):
        order = self.saved(self.order([self.pizza_line(borda="b1", split=[1, 2])]))
        self.assertEqual(order["price_alert"], "")
        self.assertIsNone(order["server_total"])

    def test_fake_name_is_flagged(self):
        """Preço certo de um Guaraná, mas com nome de pizza grande."""
        line = {"type": "item", "id": 7, "sel": {}, "qty": 4, "unit_price": 6.0, "pizza_count": 1,
                "name": "Pizza Família Calabresa + borda cheddar"}   # 4 x 6 = 24 (passa do pedido mínimo)
        self.assertEqual(self.saved(self.order([line]))["price_alert"], "diff")

    def test_unverifiable_line_is_marked_unsure(self):
        line = {"type": "item", "id": 1, "sel": None, "qty": 1, "unit_price": 50, "pizza_count": 1, "name": "Pizza"}
        self.assertEqual(self.saved(self.order([line]))["price_alert"], "unsure")

    def test_alert_reaches_kitchen_and_ticket_but_not_public_tracking(self):
        r = self.order([self.pizza_line(unit_price=0.01)])
        token = r.get_json()["track_token"]
        kitchen = self.employee().get("/api/cozinha/pedidos").get_json()["orders"]
        self.assertEqual(kitchen[-1]["price_alert"], "diff")
        ticket = print_format.pedido_para_impressao(self.db.get_order_by_token(token))
        self.assertIn("NAO CONFERE", ticket["alerta_preco"])
        public = self.client().get(f"/api/pedido/{token}").get_json()["order"]
        self.assertNotIn("price_alert", public)
        self.assertNotIn("server_total", public)


class EnforceModeTest(PriceTestCase):
    def setUp(self):
        super().setUp()
        os.environ["PRICE_ENFORCE"] = "1"

    def test_server_price_and_name_win(self):
        line = self.pizza_line(qty=2, unit_price=0.01, name="Qualquer coisa")
        order = self.saved(self.order([line]))
        real = self.app.price_line(line, self.data)
        self.assertEqual(order["items"][0]["unit_price"], real["price"])
        self.assertEqual(order["items"][0]["name"], real["name"])
        self.assertEqual(order["total"], round(real["price"] * 2, 2))
        self.assertEqual(order["price_alert"], "")

    def test_fake_name_replaced(self):
        line = {"type": "item", "id": 7, "sel": {}, "qty": 4, "unit_price": 6.0, "pizza_count": 1,
                "name": "Pizza Família Calabresa"}
        order = self.saved(self.order([line]))
        self.assertEqual(order["items"][0]["name"], "Guarana Antarctica")
        self.assertEqual(order["items"][0]["pizza_count"], 0)

    def test_unverifiable_line_is_rejected(self):
        """Antes, sem 'sel' a linha passava com o preço do navegador mesmo com enforce."""
        for sel in (None, {"size_id": "nao-existe"}):
            line = {"type": "item", "id": 1, "sel": sel, "qty": 1, "unit_price": 0.01, "pizza_count": 1, "name": "Pizza"}
            r = self.order([line])
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.get_json()["code"], "price_unverified")
        r = self.order([{"type": "nada", "id": 1, "qty": 1, "unit_price": 0.01, "name": "x"}])
        self.assertEqual(r.status_code, 409)


class CartCheckTest(PriceTestCase):
    """POST /api/carrinho/conferir (cartSyncPrices em static/cart.js)."""

    def check(self, items):
        return self.client().post("/api/carrinho/conferir", json={"items": items})

    def test_returns_server_prices(self):
        line = self.pizza_line(borda="b1")
        response = self.check([{"key": "a", "type": "item", "id": 1, "sel": line["sel"]}])
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["lines"], [{"key": "a", "status": "ok", "unit_price": line["unit_price"]}])

    def test_missing_item_is_invalid_and_bad_sel_unsure(self):
        body = self.check([
            {"key": "x", "type": "item", "id": 99999, "sel": {}},
            {"key": "y", "type": "item", "id": 1, "sel": {"size_id": "nao-existe"}},
        ]).get_json()
        self.assertEqual([l["status"] for l in body["lines"]], ["invalid", "unsure"])

    def test_bad_body(self):
        self.assertEqual(self.check("nada").status_code, 400)
        self.assertEqual(self.client().post("/api/carrinho/conferir", data="x").status_code, 400)


if __name__ == "__main__":
    unittest.main()
