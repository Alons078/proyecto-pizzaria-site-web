import time
import unittest

from tests.base import AppTestCase


class KitchenSessionTest(AppTestCase):
    def test_kitchen_password_opens_kitchen_only(self):
        emp = self.employee()
        self.assertEqual(emp.get("/api/cozinha/pedidos").status_code, 200)
        self.assertEqual(emp.get("/api/admin/data").status_code, 401)

    def test_changing_kitchen_password_logs_out(self):
        emp = self.employee()
        old = self.app.KITCHEN_PASSWORD
        try:
            self.app.KITCHEN_PASSWORD = "cozinha-nova-456"
            self.assertEqual(emp.get("/api/cozinha/pedidos").status_code, 401)
            self.assertEqual(self.client().post("/api/employee/login", json={"password": old}).status_code, 401)
            self.employee("cozinha-nova-456")
        finally:
            self.app.KITCHEN_PASSWORD = old

    def test_saving_menu_keeps_session(self):
        admin = self.open_store_with_shift()
        emp = self.employee()
        self.assertEqual(self.save_menu(self.menu(admin), admin).status_code, 200)
        self.assertEqual(emp.get("/api/cozinha/pedidos").status_code, 200)

    def test_old_shift_cookie_is_rejected(self):
        c = self.client()
        with c.session_transaction() as s:
            s["shift_id"] = 1
            s["shift_name"] = "Turno teste"
            s["shift_pw"] = "x"
        self.assertEqual(c.get("/api/cozinha/pedidos").status_code, 401)

    def test_removed_routes(self):
        emp = self.employee()
        self.assertEqual(emp.get("/api/employee/session").status_code, 404)
        self.assertEqual(emp.post("/api/employee/sale", json={"items": []}).status_code, 404)


class AdminSessionTest(AppTestCase):
    def test_copied_cookie_stops_working_after_logout(self):
        admin = self.admin()
        cookie = admin.get_cookie("session").value
        other_device = self.client()
        other_device.set_cookie("session", cookie)
        self.assertEqual(other_device.get("/api/admin/data").status_code, 200)
        admin.post("/admin/logout")
        self.assertEqual(other_device.get("/api/admin/data").status_code, 401)
        self.assertEqual(self.admin().get("/api/admin/data").status_code, 200)   # dá para entrar de novo

    def test_admin_session_expires(self):
        admin = self.admin()
        with admin.session_transaction() as s:
            s["admin_at"] = int(time.time()) - self.app.ADMIN_SESSION_MAX_S - 5
        self.assertEqual(admin.get("/api/admin/data").status_code, 401)

    def test_logout_without_session_does_not_kick_others(self):
        admin = self.admin()
        self.client().post("/admin/logout")   # alguém sem login
        self.assertEqual(admin.get("/api/admin/data").status_code, 200)

    def test_admin_still_reaches_kitchen_and_courier(self):
        admin = self.admin()
        self.assertEqual(admin.get("/api/cozinha/pedidos").status_code, 200)
        self.assertEqual(admin.get("/api/entregador/pedidos").status_code, 200)


if __name__ == "__main__":
    unittest.main()
