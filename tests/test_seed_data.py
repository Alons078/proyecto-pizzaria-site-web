import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SeedDataTest(unittest.TestCase):
    def test_data_json_has_no_shift_passwords(self):
        """O repositório é público: data.json não pode trazer senhas de turno."""
        with open(os.path.join(ROOT, "data.json"), encoding="utf-8") as f:
            data = json.load(f)
        for shift in data.get("shifts", []):
            self.assertEqual(shift.get("password", ""), "", f"turno {shift.get('id')} com senha no data.json")


if __name__ == "__main__":
    unittest.main()
