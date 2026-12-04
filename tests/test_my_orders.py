import os
import re
import unittest

from tests.base import AppTestCase, ROOT


class MyOrdersPollingTest(AppTestCase):
    def poll_interval_ms(self):
        with open(os.path.join(ROOT, "static", "meus_pedidos.js"), encoding="utf-8") as f:
            match = re.search(r"LiveRefresh\.every\(\s*load\s*,\s*(\d+)", f.read())
        self.assertIsNotNone(match, "não achei o intervalo de atualização em meus_pedidos.js")
        return int(match.group(1))

    def test_ten_minutes_of_polling_is_not_blocked(self):
        """10 minutos da página aberta (mais folga para os toques de 'voltar à aba')."""
        polls = 600_000 // self.poll_interval_ms()
        c = self.client()
        codes = [c.post("/api/meus-pedidos", json={"tokens": ["x"]}).status_code for _ in range(polls + 30)]
        self.assertNotIn(429, codes)

    def test_still_limited(self):
        c = self.client()
        codes = [c.post("/api/meus-pedidos", json={"tokens": []}).status_code
                 for _ in range(self.app.MY_ORDERS_MAX_HITS + 1)]
        self.assertEqual(codes[-1], 429)


if __name__ == "__main__":
    unittest.main()
