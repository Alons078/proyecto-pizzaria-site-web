"""Funcionários: acesso por nome e pedidos de mesa/retirada (/funcionarios)."""
from tests.base import AppTestCase


class StaffOrdersTest(AppTestCase):
    def setUp(self):
        super().setUp()
        self.admin_c = self.open_store_with_shift()
        self.app._session_sync_state["last"] = None
        self.data, self.pizza, self.drink = self.pizza_and_drink()

    def staff(self, name="Maria"):
        c = self.client()
        r = c.post("/api/funcionarios/solicitar", json={"name": name})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(c.get("/api/funcionarios/sessao").get_json()["status"], "pending")
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 401)
        reqs = self.admin_c.get("/api/admin/funcionarios/pedidos-acesso").get_json()["requests"]
        req = next(x for x in reqs if x["name"] == name and x["status"] == "pending")
        r = self.admin_c.post(f"/api/admin/funcionarios/pedidos-acesso/{req['id']}", json={"action": "aceitar"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(c.get("/api/funcionarios/sessao").get_json()["ok"])
        return c

    def line(self):
        line = {"type": "item", "id": self.drink["id"], "sel": {}, "qty": 2, "pizza_count": 0}
        priced = self.app.price_line(line, self.data)
        line["unit_price"] = priced["price"]
        line["name"] = priced["name"]
        return line

    def test_name_required(self):
        r = self.client().post("/api/funcionarios/solicitar", json={"name": " "})
        self.assertEqual(r.status_code, 400)

    def test_rejected_cannot_enter(self):
        c = self.client()
        c.post("/api/funcionarios/solicitar", json={"name": "Joana"})
        req = next(x for x in self.admin_c.get("/api/admin/funcionarios/pedidos-acesso").get_json()["requests"] if x["name"] == "Joana")
        r = self.admin_c.post(f"/api/admin/funcionarios/pedidos-acesso/{req['id']}", json={"action": "recusar"})
        self.assertEqual(c.get("/api/funcionarios/sessao").get_json()["status"], "rejected")
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 401)

    def test_requests_need_admin(self):
        self.assertEqual(self.client().get("/api/admin/funcionarios/pedidos-acesso").status_code, 401)
        self.assertEqual(self.client().post("/api/admin/funcionarios/pedidos-acesso/1", json={"action": "aceitar"}).status_code, 401)

    def test_claiton_fixed_password(self):
        c = self.client()
        self.assertEqual(c.post("/api/funcionarios/login-claiton", json={"password": "senhaforte1"}).status_code, 403)
        self.assertEqual(self.admin_c.post("/api/admin/funcionarios/claiton-senha", json={"password": "curta"}).status_code, 400)
        self.assertEqual(self.admin_c.post("/api/admin/funcionarios/claiton-senha", json={"password": "senhaforte1"}).status_code, 200)
        stored = self.db.get_meta(self.db.CLAITON_KEY)
        self.assertNotIn("senhaforte1", stored)
        self.assertEqual(c.post("/api/funcionarios/login-claiton", json={"password": "errada123"}).status_code, 401)
        self.assertEqual(c.post("/api/funcionarios/login-claiton", json={"password": "senhaforte1"}).status_code, 200)
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 200)
        # trocar a senha desconecta
        self.admin_c.post("/api/admin/funcionarios/claiton-senha", json={"password": "outrasenha9"})
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 401)

    def test_shift_password_does_not_open_staff(self):
        c = self.employee()
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 401)

    def test_staff_access_does_not_open_kitchen(self):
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

    def test_item_note_is_saved(self):
        c = self.staff()
        line = self.line()
        line["note"] = "  Pizza 1: sem cebola |   As duas: bem assada  "
        r = c.post("/api/funcionarios/pedidos", json={"mode": "mesa", "table": "3", "items": [line]})
        self.assertEqual(r.status_code, 200, r.get_json())
        o = self.db.get_order_by_token(r.get_json()["track_token"])
        self.assertEqual(o["items"][0]["note"], "Pizza 1: sem cebola | As duas: bem assada")
        # sem observação: a chave nem aparece
        r = c.post("/api/funcionarios/pedidos", json={"mode": "mesa", "table": "4", "items": [self.line()]})
        o = self.db.get_order_by_token(r.get_json()["track_token"])
        self.assertNotIn("note", o["items"][0])
        # a observação não pode ser longa demais
        line["note"] = "x" * 1000
        r = c.post("/api/funcionarios/pedidos", json={"mode": "mesa", "table": "5", "items": [line]})
        o = self.db.get_order_by_token(r.get_json()["track_token"])
        self.assertEqual(len(o["items"][0]["note"]), self.app.MAX_ITEM_NOTE)

    def test_entrega_order(self):
        c = self.staff()
        r = c.post("/api/funcionarios/pedidos", json={"mode": "entrega", "items": [self.line()]})
        self.assertEqual(r.status_code, 400)   # sem nome
        r = c.post("/api/funcionarios/pedidos", json={"mode": "entrega", "customer_name": "Lia", "items": [self.line()]})
        self.assertEqual(r.status_code, 400)   # sem endereço
        r = c.post("/api/funcionarios/pedidos", json={
            "mode": "entrega", "customer_name": "Lia", "customer_phone": "(21) 99999-0000",
            "address": "Rua A, 10, Piscinão de Ramos", "payment_method": "Dinheiro",
            "troco_paid_with": 100, "items": [self.line()]})
        self.assertEqual(r.status_code, 200, r.get_json())
        o = self.db.get_order_by_token(r.get_json()["track_token"])
        self.assertEqual(o["delivery_type"], "Entrega (delivery)")
        self.assertEqual(o["address"], "Rua A, 10, Piscinão de Ramos")
        self.assertEqual(o["customer_name"], "Lia")
        self.assertEqual(o["customer_phone"], "(21) 99999-0000")
        self.assertIsNotNone(o["delivery_fee"])           # a taxa da zona entra no total
        self.assertAlmostEqual(o["total"], self.line()["unit_price"] * 2 + o["delivery_fee"], places=2)
        self.assertEqual(o["troco_paid_with"], 100)
        mine = c.get("/api/funcionarios/pedidos").get_json()["orders"][0]
        self.assertTrue(mine["is_delivery"])
        self.assertFalse(mine["is_mesa"])
        self.assertEqual(mine["label"], "Entrega · Lia")
        # entrega quem faz é o entregador: o funcionário não marca como entregue
        kitchen = self.employee()
        for stage in ("confirmado", "preparando"):
            kitchen.post(f"/api/cozinha/pedidos/{o['id']}/avancar", json={"from_stage": stage})
        self.assertEqual(c.post(f"/api/funcionarios/pedidos/{o['id']}/entregue").status_code, 409)
        self.assertEqual(self.db.get_order_stage(o["id"]), "pronto")

    def test_mesa_and_retirada_ignore_address(self):
        c = self.staff()
        r = c.post("/api/funcionarios/pedidos", json={
            "mode": "mesa", "table": "2", "address": "Rua B, 5", "customer_phone": "123", "items": [self.line()]})
        o = self.db.get_order_by_token(r.get_json()["track_token"])
        self.assertEqual(o["address"], "")
        self.assertEqual(o["customer_phone"], "")
        self.assertIsNone(o["delivery_fee"])

    def test_remove_access_logs_out(self):
        c = self.staff("Removivel")
        req = next(x for x in self.admin_c.get("/api/admin/funcionarios/pedidos-acesso").get_json()["requests"] if x["name"] == "Removivel")
        self.admin_c.post(f"/api/admin/funcionarios/pedidos-acesso/{req['id']}", json={"action": "recusar"})
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 401)

    def test_store_closed_ends_access(self):
        c = self.staff()
        data = self.menu(self.admin_c)
        data["store"]["force_status"] = False
        self.assertEqual(self.save_menu(data, self.admin_c).status_code, 200)
        self.app._session_sync_state["last"] = None
        self.assertEqual(c.get("/api/funcionarios/pedidos").status_code, 401)
        self.assertFalse(self.admin_c.get("/api/admin/funcionarios/pedidos-acesso").get_json()["open"])
        self.assertEqual(self.client().post("/api/funcionarios/solicitar", json={"name": "Ana"}).status_code, 403)
