import unittest

from tests.base import AppTestCase


class NoSalesReadTest(AppTestCase):
    """Rotas que não usam as vendas não podem ler a tabela inteira (ela cresce
    a cada venda e deixava /produto e /promocao lentas)."""

    def setUp(self):
        super().setUp()
        self.calls = []
        self.original = self.db.load_data

        def spy(include_sales=True):
            self.calls.append(include_sales)
            return self.original(include_sales=include_sales)

        self.db.load_data = spy

    def tearDown(self):
        self.db.load_data = self.original
        super().tearDown()

    def assert_no_sales(self, response):
        self.assertLess(response.status_code, 500)
        self.assertTrue(self.calls, "a rota deveria ler o cardápio")
        self.assertNotIn(True, self.calls, "a rota leu a tabela de vendas sem precisar")

    def test_public_pages(self):
        self.assert_no_sales(self.client().get("/produto/1"))
        self.calls.clear()
        self.assert_no_sales(self.client().get("/promocao/1"))

    def test_staff_routes(self):
        self.db.load_data = self.original
        admin = self.open_store_with_shift()
        emp = self.employee()
        self.db.load_data = lambda include_sales=True: (self.calls.append(include_sales), self.original(include_sales))[1]
        for call in (lambda: admin.get("/api/admin/data"),
                     lambda: emp.get("/api/employee/session"),
                     lambda: emp.post("/api/employee/sale", json={"items": [{"item_id": 7, "qty": 1}]})):
            self.calls.clear()
            self.assert_no_sales(call())

    def test_admin_sales_still_reads_sales(self):
        admin = self.admin()
        self.calls.clear()
        self.assertEqual(admin.get("/api/admin/sales").status_code, 200)
        self.assertIn(True, self.calls)


if __name__ == "__main__":
    unittest.main()
