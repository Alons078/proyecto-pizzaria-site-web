"""Base comum das provas automáticas.

Roda o app com um banco TEMPORÁRIO (DATA_DIR numa pasta descartável) e com
dados fictícios. Nunca toca no pizzaria.db do projeto nem no data.json do
repositório (o arranque normal renomeia o data.json; aqui ele usa uma cópia).

Como rodar (na raiz do projeto):
    python -m unittest discover -s tests -t . -v
"""
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP_DIR = tempfile.mkdtemp(prefix="rey-tests-")

os.environ["DATA_DIR"] = TMP_DIR
os.environ["SECRET_KEY"] = "teste-local"
os.environ["ADMIN_PASSWORD"] = "admin-local-teste"
os.environ["DEV_PASSWORD"] = "dev-local-teste"
os.environ["TRUSTED_PROXIES"] = "0"
for _var in ("PRICE_ENFORCE", "IP_DEBUG", "RENDER"):
    os.environ.pop(_var, None)

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import db  # noqa: E402

_seed = os.path.join(TMP_DIR, "data-seed.json")
shutil.copy(os.path.join(ROOT, "data.json"), _seed)
db.OLD_JSON_PATH = _seed   # a migração inicial lê (e renomeia) a cópia, não o arquivo do repo

import app as app_module  # noqa: E402

app_module.app.testing = True

ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"]
SHIFT_PASSWORD = "turno-teste-123"
COURIER_PASSWORD = "entregador-teste-1"


class AppTestCase(unittest.TestCase):
    app = app_module
    db = db

    def setUp(self):
        self.app._rate_buckets.clear()
        getattr(self.app, "_login_failures", {}).clear()
        os.environ.pop("PRICE_ENFORCE", None)

    def tearDown(self):
        os.environ.pop("PRICE_ENFORCE", None)

    # ---------- clientes ----------
    def client(self):
        return self.app.app.test_client()

    def admin(self):
        c = self.client()
        r = c.post("/admin/login", data={"password": ADMIN_PASSWORD})
        self.assertEqual(r.status_code, 302)
        return c

    def menu(self, admin=None):
        return (admin or self.admin()).get("/api/admin/data").get_json()

    def save_menu(self, data, admin=None):
        return (admin or self.admin()).post("/api/data", json=data)

    def open_store_with_shift(self, password=SHIFT_PASSWORD):
        """Loja aberta (force_status) e um turno com senha conhecida."""
        admin = self.admin()
        data = self.menu(admin)
        data["store"]["force_status"] = True
        data["shifts"] = [{"id": 1, "name": "Turno teste", "password": password}]
        r = self.save_menu(data, admin)
        self.assertEqual(r.status_code, 200, r.get_json())
        return admin

    def employee(self, password=SHIFT_PASSWORD):
        c = self.client()
        r = c.post("/api/employee/login", json={"password": password})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    # ---------- cardápio ----------
    def pizza_and_drink(self):
        data = self.db.load_data(include_sales=False)
        pizza = next(i for i in data["items"] if i["category"] == "pizza")
        drink = min((i for i in data["items"] if i["category"] != "pizza"),
                    key=lambda i: float(i["price"] or 0))
        return data, pizza, drink
