"""Reenviar o mesmo pedido (client_ref) não cria um pedido em dobro."""
import unittest
from unittest import mock

from tests.base import AppTestCase


def payload(test, ref):
    _, _, drink = test.pizza_and_drink()
    return {
        "items": [{"type": "item", "id": drink["id"], "name": drink["name"], "qty": 30,
                   "unit_price": float(drink["price"]), "sel": {}}],
        "customer_name": "Cliente Teste", "customer_phone": "(21) 98888-7777",
        "delivery_type": "Retirada no local", "payment_method": "Pix", "client_ref": ref,
    }


class IdempotencyTest(AppTestCase):
    def test_replay_returns_same_order_even_with_store_closed(self):
        admin = self.open_store_with_shift()
        body = payload(self, "ref-abcdef-1234567890")
        first = self.client().post("/api/pedidos", json=body).get_json()
        self.assertTrue(first["ok"], first)

        data = self.menu(admin)
        data["store"]["force_status"] = False
        self.save_menu(data, admin)
        again = self.client().post("/api/pedidos", json=body).get_json()
        self.assertEqual((again["order_id"], again["track_token"], again.get("duplicate")),
                         (first["order_id"], first["track_token"], True))

    def test_concurrent_insert_returns_existing_order(self):
        self.open_store_with_shift()
        body = payload(self, "ref-concorrente-0000001")
        first = self.client().post("/api/pedidos", json=body).get_json()
        real = self.db.get_order_by_client_ref
        calls = []

        def miss_first(ref):   # o outro envio ainda não tinha gravado
            calls.append(ref)
            return None if len(calls) == 1 else real(ref)

        with mock.patch.object(self.db, "get_order_by_client_ref", miss_first):
            again = self.client().post("/api/pedidos", json=body).get_json()
        self.assertEqual(again["order_id"], first["order_id"])

    def test_invalid_ref_is_ignored_and_secrets_stay_private(self):
        self.open_store_with_shift()
        body = payload(self, "curto")
        a = self.client().post("/api/pedidos", json=body).get_json()
        b = self.client().post("/api/pedidos", json=body).get_json()
        self.assertNotEqual(a["order_id"], b["order_id"])
        orders = self.employee().get("/api/cozinha/pedidos").get_json()["orders"]
        for order in orders:
            self.assertNotIn("track_token", order)
            self.assertNotIn("client_ref", order)


if __name__ == "__main__":
    unittest.main()
