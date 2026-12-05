import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class RequirementsTest(unittest.TestCase):
    def test_gunicorn_without_known_request_smuggling(self):
        """gunicorn < 22 tem falhas conhecidas de 'request smuggling' (corrigidas em 22/23)."""
        with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as f:
            line = next(l for l in f if l.lower().startswith("gunicorn"))
        minimum = re.search(r">=\s*(\d+)", line)
        self.assertIsNotNone(minimum, line)
        self.assertGreaterEqual(int(minimum.group(1)), 23, line)


if __name__ == "__main__":
    unittest.main()
