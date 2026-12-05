import unittest

from tests.base import AppTestCase, SHIFT_PASSWORD


class PasswordMinimumTest(AppTestCase):
    def test_new_shift_password_needs_8_chars(self):
        admin = self.admin()
        data = self.menu(admin)
        data["shifts"] = [{"id": 1, "name": "Curto", "password": "abc123"}]
        r = self.save_menu(data, admin)
        self.assertEqual(r.status_code, 400)
        self.assertIn("8 caracteres", r.get_json()["error"])

    def test_unchanged_shift_password_still_saves(self):
        admin = self.open_store_with_shift()
        data = self.menu(admin)   # vem com "__unchanged__"
        self.assertEqual(self.save_menu(data, admin).status_code, 200)
        self.employee(SHIFT_PASSWORD)

    def test_courier_password_needs_8_chars(self):
        admin = self.admin()
        self.assertEqual(admin.post("/api/admin/entregador/senha", json={"password": "1234567"}).status_code, 400)
        self.assertEqual(admin.post("/api/admin/entregador/senha", json={"password": "12345678"}).status_code, 200)


class GlobalLoginLimitTest(AppTestCase):
    def setUp(self):
        super().setUp()
        self.old_max = self.app.LOGIN_GLOBAL_MAX_FAILS
        self.app.LOGIN_GLOBAL_MAX_FAILS = 5

    def tearDown(self):
        self.app.LOGIN_GLOBAL_MAX_FAILS = self.old_max
        super().tearDown()

    def _try(self, path, ip, password="errada-123", form=False):
        c = self.client()
        kwargs = {"environ_base": {"REMOTE_ADDR": ip}}
        if form:
            return c.post(path, data={"password": password}, **kwargs)
        return c.post(path, json={"password": password}, **kwargs)

    def test_changing_ip_does_not_bypass_global_limit(self):
        self.open_store_with_shift()
        codes = [self._try("/api/employee/login", f"10.1.0.{i}").status_code for i in range(8)]
        self.assertEqual(codes[:5], [401] * 5)
        self.assertEqual(codes[5:], [429] * 3)
        # Até a senha certa espera o bloqueio passar (não dá para "acertar" no meio da enxurrada).
        self.assertEqual(self._try("/api/employee/login", "10.1.0.99", SHIFT_PASSWORD).status_code, 429)

    def test_admin_and_courier_also_limited(self):
        for i in range(5):
            self._try("/admin/login", f"10.2.0.{i}", form=True)
        self.assertEqual(self._try("/admin/login", "10.2.0.50", form=True).status_code, 429)
        # Cada tela conta à parte: o bloqueio do admin não trava o entregador.
        self.assertIn(self._try("/api/entregador/login", "10.3.0.1").status_code, (401, 403))

    def test_logged_in_sessions_unaffected(self):
        self.open_store_with_shift()
        emp = self.employee()
        for i in range(6):
            self._try("/api/employee/login", f"10.4.0.{i}")
        self.assertEqual(emp.get("/api/cozinha/pedidos").status_code, 200)


if __name__ == "__main__":
    unittest.main()
