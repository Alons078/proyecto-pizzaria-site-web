"""Ações rápidas do admin novo: status da loja e estrela de destaque, sem 'Salvar'."""
from tests.base import AppTestCase


class AdminQuickActionsTest(AppTestCase):
    def test_store_status_saves_now(self):
        admin = self.admin()
        for value in (True, False, None):
            r = admin.post("/api/admin/loja/status", json={"force_status": value})
            self.assertEqual(r.status_code, 200, r.get_json())
            self.assertEqual(self.db.load_data(include_sales=False)["store"]["force_status"], value)
        self.assertEqual(admin.post("/api/admin/loja/status", json={"force_status": "x"}).status_code, 400)

    def test_featured_saves_now(self):
        admin = self.admin()
        item = self.db.load_data(include_sales=False)["items"][0]
        r = admin.post(f"/api/admin/item/{item['id']}/destaque", json={"featured": True})
        self.assertEqual(r.status_code, 200)
        again = next(i for i in self.db.load_data(include_sales=False)["items"] if i["id"] == item["id"])
        self.assertTrue(again["featured"])
        self.assertEqual(admin.post("/api/admin/item/99999/destaque", json={"featured": True}).status_code, 404)

    def test_needs_admin(self):
        c = self.client()
        self.assertEqual(c.post("/api/admin/loja/status", json={"force_status": True}).status_code, 401)
        self.assertEqual(c.post("/api/admin/item/1/destaque", json={"featured": True}).status_code, 401)
