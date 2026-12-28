from datetime import datetime

from tests.base import AppTestCase


class NewYearThemeTest(AppTestCase):
    def setUp(self):
        super().setUp()
        self.modes = self.app.NEW_YEAR_MODE, self.app.CHRISTMAS_MODE
        self.app.CHRISTMAS_MODE = ""

    def tearDown(self):
        self.app.NEW_YEAR_MODE, self.app.CHRISTMAS_MODE = self.modes
        super().tearDown()

    def test_season_dates(self):
        self.app.NEW_YEAR_MODE = ""
        for date, expected in (((2026, 12, 26), False), ((2026, 12, 27), True),
                               ((2027, 1, 6), True), ((2027, 1, 7), False)):
            self.assertEqual(self.app._is_new_year(datetime(*date)), expected, date)

    def test_replaces_christmas_on_public_pages_only(self):
        self.app.NEW_YEAR_MODE = "1"
        page = self.client().get("/").get_data(as_text=True)
        self.assertIn("/static/anonovo.js", page)
        self.assertNotIn("/static/natal.js", page)
        for path in ("/admin/login", "/funcionarios", "/cozinha", "/entregador"):
            self.assertNotIn("anonovo", self.client().get(path).get_data(as_text=True), path)
