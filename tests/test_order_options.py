"""Ligar/desligar entrega, retirada e categorias do cardápio."""
from tests.base import AppTestCase


class OrderOptionsTest(AppTestCase):
    def setUp(self):
        super().setUp()
        self.admin_c = self.open_store_with_shift()
        self.app._session_sync_state["last"] = None
        self.data, self.pizza, self.drink = self.pizza_and_drink()

    def tearDown(self):
        for key in ("delivery", "pickup", "pizza"):
            self.db.set_order_option(key, True)
        super().tearDown()

    def toggle(self, key, enabled):
        r = self.admin_c.post("/api/admin/loja/opcoes", json={"key": key, "enabled": enabled})
        self.assertEqual(r.status_code, 200, r.get_json())

    def order(self, item, delivery="Retirada no local"):
        line = {"type": "item", "id": item["id"], "sel": {"size_id": self.data["pizza_sizes"][0]["id"]},
                "qty": 20, "unit_price": 50, "name": item["name"]}
        return self.client().post("/api/pedidos", json={
            "items": [line], "customer_name": "Ana", "customer_phone": "21999998888",
            "delivery_type": delivery, "address": "Ramos, Rua A 10"})

    def test_needs_admin(self):
        r = self.client().post("/api/admin/loja/opcoes", json={"key": "pizza", "enabled": False})
        self.assertEqual(r.status_code, 401)

    def test_delivery_and_pickup(self):
        self.toggle("delivery", False)
        self.assertEqual(self.order(self.drink, "Entrega (delivery)").status_code, 403)
        self.assertEqual(self.order(self.drink).status_code, 200)
        self.toggle("delivery", True)
        self.toggle("pickup", False)
        self.assertEqual(self.order(self.drink).status_code, 403)

    def test_category_off(self):
        self.toggle("pizza", False)
        self.assertEqual(self.order(self.pizza).status_code, 409)
        self.assertEqual(self.order(self.drink).status_code, 200)
        sneaky = {**self.pizza, "id": f"0{self.pizza['id']}"}
        self.assertEqual(self.order(sneaky).status_code, 409)
        public = self.client().get("/api/data").get_json()
        self.assertFalse(any(i["available"] for i in public["items"] if i["category"] == "pizza"))
        # o cardápio salvo não muda
        self.assertTrue(next(i for i in self.db.load_data()["items"] if i["id"] == self.pizza["id"])["available"])
