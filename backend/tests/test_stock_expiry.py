"""Batch-wise stock, expiry alerts with party name, expiry return to supplier, write-off, adjustments, shortage."""
from datetime import timedelta

from .conftest import TODAY, days


def _set_expiry(medicine_id, delta_days):
    from app.database import SessionLocal
    from app.models import Batch
    db = SessionLocal()
    for b in db.query(Batch).filter(Batch.medicine_id == medicine_id):
        b.expiry_date = TODAY + timedelta(days=delta_days)
    db.commit()
    db.close()


def test_stock_register_statuses(shop):
    meds = {}
    for name, d in (("Expired", -2), ("Critical", 10), ("Warning", 60), ("Fine", 400)):
        m = shop.medicine(name=f"{name} {shop.tag}")
        shop.stock(m, expiry=days(max(d, 1)))
        if d < 0:
            _set_expiry(m["id"], d)
        meds[name] = m
    rows = {r["medicine_name"].split()[0]: r for r in shop.owner.ok("get", "/api/stock/batches")}
    assert rows["Expired"]["expiry_status"] == "EXPIRED"
    assert rows["Critical"]["expiry_status"] == "CRITICAL"
    assert rows["Warning"]["expiry_status"] == "WARNING"
    assert rows["Fine"]["expiry_status"] == "OK"
    only = shop.owner.ok("get", "/api/stock/batches?status=CRITICAL")
    assert [r["medicine_name"].split()[0] for r in only] == ["Critical"]
    assert "stock_value_cost" not in shop.cashier.ok("get", "/api/stock/batches")[0]


def test_expiry_alerts_have_party_name(shop):
    m = shop.medicine()
    shop.stock(m, expiry=days(15))
    a = shop.owner.ok("get", "/api/stock/alerts/expiry")
    row = a["groups"]["CRITICAL"][0]
    assert row["supplier_name"] == "Shree Distributors" and row["supplier_phone"] == "9822000000"
    assert a["totals"]["CRITICAL"] > 0


def test_expiry_windows_follow_shop_settings(shop):
    shop.owner.ok("put", "/api/shops/current", {"near_expiry_days": 60, "expiry_alert_days": 120})
    m = shop.medicine()
    shop.stock(m, expiry=days(50))
    assert shop.owner.ok("get", "/api/stock/alerts/expiry")["groups"]["CRITICAL"]


def test_expiry_return_to_supplier(shop):
    m = shop.medicine(upp=10)
    shop.stock(m, expiry=days(20), packs=3, rate=40)
    batch = shop.owner.ok("get", "/api/stock/alerts/expiry")["groups"]["CRITICAL"][0]
    r = shop.owner.ok("post", "/api/stock/supplier-returns", {"supplier_id": shop.supplier["id"], "return_type": "EXPIRY",
                                                             "items": [{"batch_id": batch["batch_id"]}]})
    assert r["return_no"].startswith("DN-W-") and r["amount"] == 120 and r["items"][0]["qty_units"] == 30
    assert shop.owner.ok("get", f"/api/medicines/{m['id']}")["stock_units"] == 0
    lst = shop.owner.ok("get", "/api/stock/supplier-returns")
    shop.owner.ok("put", f"/api/stock/supplier-returns/{lst[0]['id']}", {"credit_note_no": "CN-9"})
    assert shop.owner.ok("get", "/api/stock/supplier-returns")[0]["status"] == "CREDIT_RECEIVED"
    assert shop.owner.post("/api/stock/supplier-returns", {"items": [{"batch_id": batch["batch_id"]}]}).status_code == 400


def test_write_off_expired(shop):
    m = shop.medicine()
    shop.stock(m)
    _set_expiry(m["id"], -1)
    bid = shop.owner.ok("get", "/api/stock/alerts/expiry")["groups"]["EXPIRED"][0]["batch_id"]
    assert shop.owner.ok("post", "/api/stock/expired/remove", {"batch_ids": [bid]})["removed_batches"] == 1
    assert shop.owner.ok("get", f"/api/medicines/{m['id']}")["stock_units"] == 0


def test_adjust_stock_rules(shop):
    m = shop.medicine(upp=10)
    shop.stock(m, packs=1)
    bid = shop.owner.ok("get", f"/api/medicines/{m['id']}")["batches"][0]["id"]
    assert shop.owner.ok("post", "/api/stock/adjust", {"batch_id": bid, "qty_units": -3, "reason": "DAMAGE"})["qty_units"] == 7
    assert shop.owner.post("/api/stock/adjust", {"batch_id": bid, "qty_units": 5, "reason": "DAMAGE"}).status_code == 400
    assert shop.owner.post("/api/stock/adjust", {"batch_id": bid, "qty_units": -50, "reason": "ADJUSTMENT"}).status_code == 400
    assert shop.cashier.post("/api/stock/adjust", {"batch_id": bid, "qty_units": 1, "reason": "ADJUSTMENT"}).status_code == 403
    moves = shop.owner.ok("get", f"/api/stock/movements?batch_id={bid}")
    assert {mv["movement_type"] for mv in moves} == {"PURCHASE", "DAMAGE"}


def test_low_stock_list(shop):
    m = shop.medicine(reorder=3, upp=10)
    shop.stock(m, packs=1)
    rows = shop.owner.ok("get", "/api/stock/alerts/low-stock")
    r = next(r for r in rows if r["medicine_id"] == m["id"])
    assert r["stock_units"] == 10 and r["suggested_order_packs"] == 5


def test_dashboard_counts(shop):
    m = shop.medicine(reorder=5)
    shop.stock(m, expiry=days(10), packs=1)
    d = shop.owner.ok("get", "/api/reports/dashboard")
    assert d["expiry"]["critical"] >= 1 and d["low_stock"] >= 1 and len(d["trend"]) == 7
