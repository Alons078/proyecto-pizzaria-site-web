"""Entregador: aba "Na cozinha" (sem alarme) e aviso de entrega cancelada."""
from tests.base import AppTestCase


class CourierUpcomingTest(AppTestCase):
    def setUp(self):
        super().setUp()
        self.admin_c = self.open_store_with_shift()
        self.assertEqual(self.admin_c.post("/api/admin/entregador/senha", json={"password": "entregador123"}).status_code, 200)
        self.data, _, self.drink = self.pizza_and_drink()

    def order(self, delivery=True):
        line = {"type": "item", "id": self.drink["id"], "sel": {}, "qty": 5, "pizza_count": 0}
        p = self.app.price_line(line, self.data)
        line.update(unit_price=p["price"], name=p["name"])
        r = self.client().post("/api/pedidos", json={"items": [line], "customer_name": "Ana", "customer_phone": "21988887777",
                                                     "delivery_type": "Retirada no local", "payment_method": "Pix"})
        oid = r.get_json()["order_id"]
        if delivery:
            conn = self.db.get_connection()
            conn.execute("UPDATE orders SET delivery_type = ?, address = 'Rua X, 1' WHERE id = ?", (self.db.DELIVERY_TYPE_VALUE, oid))
            conn.commit(); conn.close()
        return oid

    def courier(self):
        c = self.client()
        self.assertEqual(c.post("/api/entregador/login", json={"password": "entregador123"}).status_code, 200)
        return c

    def test_upcoming_lists_only_delivery_in_kitchen(self):
        d1 = self.order()
        d2 = self.order()
        r1 = self.order(delivery=False)
        kitchen = self.employee()
        kitchen.post(f"/api/cozinha/pedidos/{d2}/avancar", json={"from_stage": "confirmado"})
        data = self.courier().get("/api/entregador/pedidos").get_json()
        up = {o["id"]: o["stage"] for o in data["upcoming"]}
        self.assertEqual(up, {d1: "confirmado", d2: "preparando"})
        self.assertNotIn(r1, up)
        self.assertEqual(data["orders"], [])

    def test_cancelled_delivery_is_reported(self):
        d1 = self.order()
        r1 = self.order(delivery=False)
        kitchen = self.employee()
        kitchen.post(f"/api/cozinha/pedidos/{d1}/cancelar")
        kitchen.post(f"/api/cozinha/pedidos/{r1}/cancelar")
        data = self.courier().get("/api/entregador/pedidos").get_json()
        self.assertEqual([o["id"] for o in data["cancelled"]], [d1])
        self.assertEqual(data["upcoming"], [])
