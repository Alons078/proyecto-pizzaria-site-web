"""Funcionários: código da noite e pedidos de mesa/retirada (/funcionarios)."""
from tests.base import AppTestCase


class StaffOrdersTest(AppTestCase):
    def setUp(self):
        super().setUp()
        self.admin_c = self.open_store_with_shift()
        self.app._session_sync_state["last"] = None
        self.data, self.pizza, self.drink = self.pizza_and_drink()

    def code(self):
        r = self.admin_c.get("/api/admin/codigo-noite").get_json()
        self.assertTrue(r["open"])
        return r["code"]

    def staff(self):
        c = self.client()
        r = c.post("/api/funcionarios/login", json={"code": self.code()})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def line(self):
        line = {"type": "item", "id": self.drink["id"], "sel": {}, "qty": 2, "pizza_count": 0}
        priced = self.app.price_line(line, self.data)
        line["unit_price"] = priced["price"]
        line["name"] = priced["name"]
        return line

    def test_code_is_stable_and_6_digits(self):
        a, b = self.code(), self.code()
        self.assertEqual(a, b)
        self.assertRegex(a, r"^\d{6}$")

    def test_wrong_code_rejected(self):
        wrong = "000000" if self.code() != "000000" else "111111"
        r = self.client().post("/api/funcionarios/login", json={"code": wrong})
        self.assertEqual(r.status_code, 401)

    def test_shift_password_does_not_open_staff(self):
        c = self.employee()
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 401)

    def test_staff_code_does_not_open_kitchen(self):
        c = self.staff()
        self.assertEqual(c.get("/api/cozinha/pedidos").status_code, 401)

    def test_mesa_order_flow(self):
        c = self.staff()
        r = c.post("/api/funcionarios/pedidos", json={
            "mode": "mesa", "table": "7", "customer_name": "Ana",
            "payment_method": "Pix", "notes": "sem gelo", "items": [self.line()]})
        self.assertEqual(r.status_code, 200, r.get_json())
        order_id = r.get_json()["order_id"]

        orders = c.get("/api/funcionarios/pedidos").get_json()["orders"]
        self.assertEqual(orders[0]["id"], order_id)
        self.assertEqual(orders[0]["label"], "Mesa 7")
        self.assertTrue(orders[0]["is_mesa"])
        self.assertEqual(orders[0]["stage"], "confirmado")

        kitchen = self.employee()
        k = kitchen.get("/api/cozinha/pedidos").get_json()["orders"]
        mine = next(o for o in k if o["id"] == order_id)
        self.assertTrue(mine["is_mesa"])
        self.assertEqual(mine["customer_name"], "Mesa 7 · Ana")

        # não pronto ainda -> não dá para marcar entregue
        self.assertEqual(c.post(f"/api/funcionarios/pedidos/{order_id}/entregue").status_code, 409)
        for stage in ("confirmado", "preparando"):
            kitchen.post(f"/api/cozinha/pedidos/{order_id}/avancar", json={"from_stage": stage})
        self.assertEqual(c.post(f"/api/funcionarios/pedidos/{order_id}/entregue").status_code, 200)
        self.assertEqual(c.get("/api/funcionarios/pedidos").get_json()["orders"][0]["stage"], "entregue")

    def test_retirada_requires_name(self):
        c = self.staff()
        r = c.post("/api/funcionarios/pedidos", json={"mode": "retirada", "items": [self.line()]})
        self.assertEqual(r.status_code, 400)
        r = c.post("/api/funcionarios/pedidos", json={"mode": "retirada", "customer_name": "João", "items": [self.line()]})
        self.assertEqual(r.status_code, 200, r.get_json())
        o = self.db.get_order_by_token(r.get_json()["track_token"])
        self.assertEqual(o["delivery_type"], "Retirada no local")
        self.assertEqual(o["address"], "")

    def test_new_code_logs_everyone_out(self):
        c = self.staff()
        old = self.code()
        r = self.admin_c.post("/api/admin/codigo-noite/novo").get_json()
        self.assertNotEqual(r["code"], old)
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 401)

    def test_store_closed_ends_code(self):
        c = self.staff()
        data = self.menu(self.admin_c)
        data["store"]["force_status"] = False
        self.assertEqual(self.save_menu(data, self.admin_c).status_code, 200)
        self.app._session_sync_state["last"] = None
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 401)
        self.assertFalse(self.admin_c.get("/api/admin/codigo-noite").get_json()["open"])

    def test_next_night_gets_new_code(self):
        old = self.code()
        for status in (False, True):
            data = self.menu(self.admin_c)
            data["store"]["force_status"] = status
            self.assertEqual(self.save_menu(data, self.admin_c).status_code, 200)
            self.app._session_sync_state["last"] = None
            self.app._staff_night()
        # Mesmo que por azar saia o mesmo número, a noite (sid) mudou.
        stored = self.db.get_staff_code()
        self.assertEqual(stored["sid"], self.db.get_current_store_session()["id"])
        self.assertRegex(self.code(), r"^\d{6}$")
        self.assertIsNotNone(old)
