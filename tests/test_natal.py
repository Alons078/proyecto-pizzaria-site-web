import unittest
from datetime import datetime

from tests.base import AppTestCase

PUBLIC_PAGES = ("/", "/produto/1", "/promocao/1", "/carrinho", "/meus-pedidos", "/pedido/x",
                "/privacidade", "/termos", "/nao-existe")


class ChristmasThemeTest(AppTestCase):
    """O tema de Natal liga e desliga sozinho e nunca entra nas telas internas."""

    def setUp(self):
        super().setUp()
        self.original_mode = self.app.CHRISTMAS_MODE

    def tearDown(self):
        self.app.CHRISTMAS_MODE = self.original_mode
        super().tearDown()

    def page(self, path, mode):
        self.app.CHRISTMAS_MODE = mode
        return self.client().get(path).get_data(as_text=True)

    def test_season_dates(self):
        self.app.CHRISTMAS_MODE = ""
        for date, expected in (((2026, 11, 30, 23, 59), False), ((2026, 12, 1), True), ((2026, 12, 31), True),
                               ((2027, 1, 6, 23, 59), True), ((2027, 1, 7), False), ((2027, 7, 1), False)):
            self.assertEqual(self.app._is_christmas(datetime(*date)), expected, date)

    def test_env_overrides_date(self):
        self.app.CHRISTMAS_MODE = "0"
        self.assertFalse(self.app._is_christmas(datetime(2026, 12, 25)))
        self.app.CHRISTMAS_MODE = "1"
        self.assertTrue(self.app._is_christmas(datetime(2026, 7, 1)))

    def test_public_pages(self):
        for path in PUBLIC_PAGES:
            on, off = self.page(path, "1"), self.page(path, "0")
            self.assertIn("/static/natal.js", on, path)
            self.assertIn('<body class="natal">', on, path)
            self.assertNotIn("natal", off, path)
            self.assertNotIn("tem-gorro", off, path)

    def test_staff_pages_stay_plain(self):
        for path in ("/admin/login", "/funcionarios", "/cozinha", "/entregador"):
            self.assertNotIn("natal.js", self.page(path, "1"), path)

    def test_hat_only_on_the_known_logo(self):
        self.app.CHRISTMAS_MODE = "1"
        self.assertTrue(self.app._christmas_hat("/static/uploads/logo-transparente.png"))
        self.assertFalse(self.app._christmas_hat("/static/uploads/outro.png"))
        self.assertFalse(self.app._christmas_hat(None))


if __name__ == "__main__":
    unittest.main()
