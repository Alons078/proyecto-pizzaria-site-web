"""Resumo da noite: a noite vai do meio-dia ao meio-dia seguinte, abra a loja cedo ou tarde."""
from datetime import timedelta

from tests.base import AppTestCase


class NightSummaryTest(AppTestCase):
    def setUp(self):
        super().setUp()
        self.admin_c = self.open_store_with_shift()
        data, pizza, self.drink = self.pizza_and_drink()
        self.data = data

    def make_order(self, created_at, stage="entregue"):
        line = {"type": "item", "id": self.drink["id"], "sel": {}, "qty": 5, "pizza_count": 0}
        p = self.app.price_line(line, self.data)
        line.update(unit_price=p["price"], name=p["name"])
        r = self.client().post("/api/pedidos", json={"items": [line], "customer_name": "Teste", "customer_phone": "21988887777",
                                                     "delivery_type": "Retirada no local", "payment_method": "Pix"})
        self.assertEqual(r.status_code, 200, r.get_json())
        oid = r.get_json()["order_id"]
        conn = self.db.get_connection()
        conn.execute("UPDATE orders SET created_at = ?, stage = ? WHERE id = ?", (created_at.isoformat(timespec="seconds"), stage, oid))
        conn.commit(); conn.close()
        return oid

    def test_night_groups_early_and_late_orders(self):
        app = self.app
        night = app._business_date(self.db.now_store()) - timedelta(days=1)
        start, _ = app._night_bounds(night)
        early = self.make_order(start + timedelta(hours=5, minutes=30))     # 17:30
        mid = self.make_order(start + timedelta(hours=11))                   # 23:00
        late = self.make_order(start + timedelta(hours=13, minutes=30))      # 01:30
        other = self.make_order(start + timedelta(days=1, hours=7))          # noite seguinte
        r = self.admin_c.get(f"/api/admin/pedidos/historico?period=night&night={night.isoformat()}").get_json()
        ids = {o["id"] for o in r["orders"]}
        self.assertEqual(ids, {early, mid, late})
        self.assertNotIn(other, ids)
        self.assertEqual(r["night"]["date"], night.isoformat())
        self.assertIn(night.isoformat(), [n["date"] for n in r["nights"]])
        self.assertEqual(r["courier"], {"deliveries": 0, "fees": 0})

    def test_test_opening_after_close_does_not_hide_the_night(self):
        """Abrir a loja de madrugada para testar não pode esvaziar o 'Noite'."""
        app = self.app
        now = self.db.now_store()
        night = app._business_date(now)
        start, _ = app._night_bounds(night)
        oid = self.make_order(min(now, start + timedelta(hours=8)))
        for value in (False, True):   # fecha e abre de novo "para testar"
            self.admin_c.post("/api/admin/loja/status", json={"force_status": value})
        r = self.admin_c.get("/api/admin/pedidos/historico?period=today").get_json()
        self.assertIn(oid, {o["id"] for o in r["orders"]})
        self.assertEqual(r["current_night"], night.isoformat())

    def test_bad_night_falls_back_to_today(self):
        r = self.admin_c.get("/api/admin/pedidos/historico?period=night&night=xx").get_json()
        self.assertEqual(r["night"]["date"], r["current_night"])
