"""Avisos de status para o cliente (webpush simulado: nada sai para a rede)."""
import base64
import json
import unittest
from unittest import mock

from tests.base import AppTestCase, COURIER_PASSWORD


def b64(n):
    return base64.urlsafe_b64encode(b"a" * n).rstrip(b"=").decode()


def sub(name="a"):
    return {"endpoint": f"https://fcm.googleapis.com/fcm/send/{name}", "keys": {"p256dh": b64(65), "auth": b64(16)}}


class Gone(Exception):
    def __init__(self):
        super().__init__("gone")
        self.response = type("R", (), {"status_code": 410})()


class CustomerPushTest(AppTestCase):
    def setUp(self):
        super().setUp()
        self.sent = []
        patcher = mock.patch.object(self.app, "webpush", lambda **kw: self.sent.append(kw))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.admin_client = self.open_store_with_shift()

    def order(self, delivery=False, name="x"):
        _, _, drink = self.pizza_and_drink()
        body = {
            "items": [{"type": "item", "id": drink["id"], "name": drink["name"], "qty": 30,
                       "unit_price": float(drink["price"]), "sel": {}}],
            "customer_name": "Cliente Teste", "customer_phone": "(21) 98888-7777",
            "delivery_type": "Entrega (delivery)" if delivery else "Retirada no local",
            "address": "Rua Teste 123" if delivery else "", "payment_method": "Pix",
        }
        self.app._rate_buckets.clear()
        r = self.client().post("/api/pedidos", json=body).get_json()
        self.assertTrue(r["ok"], r)
        return r["order_id"], r["track_token"]

    def subscribe(self, token, name="a"):
        r = self.client().post(f"/api/pedido/{token}/push/subscribe", json=sub(name))
        self.assertEqual(r.status_code, 200, r.get_json())

    def drain(self):
        if self.app._customer_push_executor:
            self.app._customer_push_executor.submit(lambda: None).result(timeout=10)

    def advance(self, client, order_id, stage):
        r = client.post(f"/api/cozinha/pedidos/{order_id}/avancar", json={"from_stage": stage})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.drain()

    def bodies(self):
        return [json.loads(k["data"])["body"] for k in self.sent]

    def test_pickup_flow_and_cleanup_after_final_stage(self):
        order_id, token = self.order()
        _, other = self.order()
        self.subscribe(token, "a")
        self.subscribe(other, "b")
        kitchen = self.employee()
        for stage in ("confirmado", "preparando", "pronto"):
            self.advance(kitchen, order_id, stage)
        self.assertEqual(self.bodies(), [
            "Seu pedido está em preparação.",
            "Seu pedido está pronto. Pode vir retirar!",
            "Pedido entregue. Bom apetite!",
        ])
        self.assertTrue(all(k["subscription_info"]["endpoint"].endswith("/a") for k in self.sent))
        self.assertEqual(json.loads(self.sent[0]["data"])["url"], f"/pedido/{token}")
        self.assertEqual(self.sent[0]["headers"]["Topic"], f"pedido-{order_id}")
        self.assertEqual(self.db.list_order_push_subs(order_id), [])
        self.assertEqual(len(self.db.list_push_subs()), 0)

    def test_delivery_courier_paths(self):
        order_id, token = self.order(delivery=True)
        self.subscribe(token)
        kitchen = self.employee()
        self.advance(kitchen, order_id, "confirmado")
        self.advance(kitchen, order_id, "preparando")
        r = self.admin_client.post("/api/admin/entregador/senha", json={"password": COURIER_PASSWORD})
        self.assertEqual(r.status_code, 200, r.get_json())
        courier = self.client()
        r = courier.post("/api/entregador/login", json={"password": COURIER_PASSWORD})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(courier.post(f"/api/entregador/pedidos/{order_id}/sair").status_code, 200)
        self.drain()
        self.assertEqual(courier.post(f"/api/entregador/pedidos/{order_id}/entregar").status_code, 200)
        self.drain()
        self.assertEqual(self.bodies()[1:], [
            "Seu pedido está pronto e já vai sair para entrega.",
            "Seu pedido saiu para entrega.",
            "Pedido entregue. Bom apetite!",
        ])

    def test_staff_delivered_path(self):
        order_id, token = self.order()
        self.subscribe(token)
        with mock.patch.object(self.app, "_staff_session_valid", lambda: ("sid", "x")), \
                mock.patch.object(self.db, "staff_order_session", lambda _id: "sid"):
            kitchen = self.employee()
            self.advance(kitchen, order_id, "confirmado")
            self.advance(kitchen, order_id, "preparando")
            view = self.app.app.view_functions["staff_mark_delivered"].__wrapped__
            with self.app.app.test_request_context(method="POST"):
                view(order_id)
        self.drain()
        self.assertEqual(self.bodies()[-1], "Pedido entregue. Bom apetite!")

    def test_kitchen_cancel_pushes_but_customer_cancel_and_edit_do_not(self):
        order_id, token = self.order()
        self.subscribe(token)
        kitchen = self.employee()
        r = kitchen.post(f"/api/cozinha/pedidos/{order_id}/editar", json={"notes": "sem cebola"})
        self.drain()
        self.assertEqual(self.sent, [], r.get_json())
        self.assertEqual(kitchen.post(f"/api/cozinha/pedidos/{order_id}/cancelar").status_code, 200)
        self.drain()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("cancelado", self.bodies()[0])

        second, token2 = self.order()
        self.subscribe(token2)
        self.assertEqual(self.client().post(f"/api/pedido/{token2}/cancelar").status_code, 200)
        self.drain()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.db.list_order_push_subs(second), [])

    def test_stale_stage_is_skipped_and_gone_endpoint_removed(self):
        order_id, token = self.order()
        self.subscribe(token)
        self.app._send_customer_push(order_id, "pronto")
        self.assertEqual(self.sent, [])
        self.advance(self.employee(), order_id, "confirmado")

        def gone(**kw):
            raise Gone()

        with mock.patch.object(self.app, "webpush", gone):
            self.app._send_customer_push(order_id, "preparando")
        self.assertEqual(self.db.list_order_push_subs(order_id), [])

    def test_validation(self):
        order_id, token = self.order()
        url = f"/api/pedido/{token}/push/subscribe"
        c = self.client()
        bad = [
            {**sub(), "endpoint": "https://evil.example/x"},
            {**sub(), "keys": "x"},
            {**sub(), "keys": {"p256dh": b64(10), "auth": b64(16)}},
            {**sub(), "endpoint": sub()["endpoint"] + "a" * 1000},
            [1, 2],
        ]
        for body in bad:
            self.assertEqual(c.post(url, json=body).status_code, 400, body)
        self.assertEqual(c.post("/api/pedido/nao-existe/push/subscribe", json=sub()).status_code, 404)
        for i in range(7):
            self.subscribe(token, f"d{i}")
        self.assertEqual(len(self.db.list_order_push_subs(order_id)), 5)
        r = c.post(f"/api/pedido/{token}/push/unsubscribe", json={"endpoint": sub("d6")["endpoint"]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.db.list_order_push_subs(order_id)), 4)
        self.employee().post(f"/api/cozinha/pedidos/{order_id}/cancelar")
        self.drain()
        self.assertEqual(c.post(url, json=sub()).status_code, 409)

    def test_key_and_worker(self):
        r = self.client().get("/api/push/key").get_json()
        self.assertTrue(r["enabled"] and r["key"])
        w = self.client().get("/cliente-sw.js")
        self.assertEqual(w.headers["Cache-Control"], "no-cache")
        w.close()


if __name__ == "__main__":
    unittest.main()
