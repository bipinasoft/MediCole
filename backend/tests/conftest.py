"""Shared fixtures. Every test gets its own freshly onboarded shop, so tests never depend on each other.

Run:  cd backend && pip install -r requirements-dev.txt && pytest
"""
import os
import sys
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

import pytest

_DB = Path(tempfile.mkdtemp()) / "test.db"
os.environ.update({
    "APP_MODE": "server",
    "DATABASE_URL": f"sqlite:///{_DB.as_posix()}",
    "RN_ENV_FILE": str(_DB.parent / "no.env"),
    "SECRET_KEY": "test-secret-key-that-is-long-enough-for-hs256",
    "SUPERADMIN_USERNAME": "superadmin",
    "SUPERADMIN_PASSWORD": "Admin@123",
    "AUTO_SYNC_MINUTES": "0",
    "RN_DISABLE_SCHEDULER": "1",
})
for k in ("WA_PROVIDER", "WA_TOKEN", "ANTHROPIC_API_KEY"):
    os.environ.pop(k, None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.utils import ist_today  # noqa: E402

TODAY = ist_today()


def days(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def _login(client, username, password):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


class Api:
    """Small helper: calls the API as one user, raising readable errors."""

    def __init__(self, client, token, shop_id=None):
        self.c, self.token, self.shop_id = client, token, shop_id

    def h(self):
        h = {"Authorization": f"Bearer {self.token}"}
        if self.shop_id:
            h["X-Shop-Id"] = self.shop_id
        return h

    def get(self, path, **kw):
        return self.c.get(path, headers=self.h(), **kw)

    def post(self, path, json=None, **kw):
        return self.c.post(path, headers=self.h(), json=json if json is not None else ({} if "files" not in kw and "data" not in kw else None), **kw)

    def put(self, path, json=None):
        return self.c.put(path, headers=self.h(), json=json or {})

    def delete(self, path):
        return self.c.delete(path, headers=self.h())

    def ok(self, method, path, json=None, status=200, **kw):
        r = getattr(self, method)(path, json, **kw) if method in ("post", "put") else getattr(self, method)(path, **kw)
        assert r.status_code == status, f"{method.upper()} {path} -> {r.status_code}: {r.text}"
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r


@pytest.fixture(scope="session")
def superadmin(client):
    return Api(client, _login(client, "superadmin", "Admin@123"))


class Shop:
    """A fresh shop with an owner, staff of every role, a supplier and some stock."""

    def __init__(self, client, sa, plan="PRO", **shop_fields):
        tag = uuid.uuid4().hex[:6]
        self.client, self.tag = client, tag
        self.owner_username = f"own{tag}"
        data = sa.ok("post", "/api/shops", {
            "name": f"Test Pharmacy {tag}", "city": "Pune", "state": "Maharashtra", "gstin": "27ABCDE1234F1Z5",
            "drug_license_20": "MH-20-1", "drug_license_21": "MH-21-1", "pharmacist_name": "Asha",
            "invoice_prefix": "TP", "plan": plan, "admin_username": self.owner_username,
            "admin_password": "Owner@123", "admin_full_name": "Owner One", **shop_fields})
        self.shop = data
        self.id = data["id"]
        self.owner = Api(client, _login(client, self.owner_username, "Owner@123"))
        self.users = {}
        for role in ("PHARMACIST", "CASHIER", "STOCK_KEEPER", "ACCOUNTANT"):
            un = f"{role[:4].lower()}{tag}"
            self.owner.ok("post", "/api/users", {"username": un, "full_name": role.title(), "role": role, "password": "Staff@123"})
            self.users[role] = Api(client, _login(client, un, "Staff@123"))
        self.pharmacist, self.cashier = self.users["PHARMACIST"], self.users["CASHIER"]
        self.supplier = self.owner.ok("post", "/api/suppliers", {"name": "Shree Distributors", "phone": "9822000000",
                                                               "gstin": "27AAAAA0000A1Z5"})

    def medicine(self, name=None, schedule="OTC", upp=10, gst=5, barcode=None, reorder=0, **kw):
        return self.owner.ok("post", "/api/medicines", {
            "name": name or f"Med {uuid.uuid4().hex[:5]}", "generic_name": kw.pop("generic_name", "Paracetamol 500mg"),
            "manufacturer": "Acme", "schedule": schedule, "units_per_pack": upp, "gst_rate": gst,
            "barcode": barcode, "reorder_level": reorder, **kw})

    def stock(self, med, batch="B1", expiry=None, packs=10, mrp=100.0, rate=60.0, free=0, invoice=None, gst=None):
        item = {"medicine_id": med["id"], "batch_no": batch, "expiry_date": expiry or days(400), "qty_packs": packs,
                "free_packs": free, "purchase_rate": rate, "mrp": mrp}
        if gst is not None:
            item["gst_rate"] = gst
        return self.owner.ok("post", "/api/stock/purchases", {
            "supplier_id": self.supplier["id"], "invoice_no": invoice or uuid.uuid4().hex[:8], "items": [item]})

    def sell(self, api=None, status=200, **payload):
        api = api or self.owner
        payload.setdefault("payment_mode", "CASH")
        return api.ok("post", "/api/sales", payload, status=status)


@pytest.fixture
def shop(client, superadmin):
    return Shop(client, superadmin)


@pytest.fixture
def make_shop(client, superadmin):
    return lambda **kw: Shop(client, superadmin, **kw)
