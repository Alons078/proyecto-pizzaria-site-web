import unittest

from tests.base import AppTestCase


class PrintTokenTest(AppTestCase):
    def test_stale_admin_tab_does_not_revert_token(self):
        admin = self.admin()
        stale = self.menu(admin)                      # aba aberta ANTES de gerar o token
        token = admin.post("/api/admin/print-token/regenerate").get_json()["token"]
        self.assertEqual(self.save_menu(stale, admin).status_code, 200)
        r = self.client().get("/api/pedidos/pendentes", headers={"X-Print-Token": token})
        self.assertEqual(r.status_code, 200)

    def test_menu_save_cannot_set_token(self):
        admin = self.admin()
        token = admin.post("/api/admin/print-token/regenerate").get_json()["token"]
        data = self.menu(admin)
        data["store"]["print_agent_token"] = "inventado"
        self.assertEqual(self.save_menu(data, admin).status_code, 200)
        self.assertEqual(self.db.load_data(include_sales=False)["store"]["print_agent_token"], token)


if __name__ == "__main__":
    unittest.main()
