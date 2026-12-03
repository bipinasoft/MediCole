"""GST billing: FEFO, strip/loose, prescription rules, expired alert, discounts & approval, bill date lock,
credit, loyalty, returns, cancellation & bill lock, numbering, public bill link."""
import re

from .conftest import TODAY, days


def item(m, qty=1, unit="PACK", **kw):
    return {"medicine_id": m["id"], "qty": qty, "unit_type": unit, **kw}


def test_simple_cash_bill_gst_split(shop):
    m = shop.medicine(upp=10, gst=5)
    shop.stock(m, mrp=105)
    s = shop.sell(items=[item(m, 2)])
    assert s["net_amount"] == 210 and s["taxable_amount"] == 200 and s["cgst"] == 5 and s["sgst"] == 5
    assert s["paid_amount"] == 210 and s["items"][0]["hsn_code"] == "3004"
    assert re.fullmatch(r"TP-W-\d{4}-00001", s["bill_no"])
    assert shop.sell(items=[item(m)])["bill_no"].endswith("00002")


def test_fefo_picks_earliest_expiry_and_splits(shop):
    m = shop.medicine(upp=10)
    shop.stock(m, batch="LATE", expiry=days(600), packs=5)
    shop.stock(m, batch="EARLY", expiry=days(100), packs=1)
    s = shop.sell(items=[item(m, 2)])
    assert [i["batch_no"] for i in s["items"]] == ["EARLY", "LATE"] and [i["qty_units"] for i in s["items"]] == [10, 10]


def test_loose_tablet_price(shop):
    m = shop.medicine(upp=10)
    shop.stock(m, mrp=50)
    s = shop.sell(items=[item(m, 3, "UNIT")])
    assert s["items"][0]["qty_units"] == 3 and s["net_amount"] == 15


def test_loose_sale_can_be_turned_off(shop):
    shop.owner.ok("put", "/api/shops/current", {"allow_loose_sale": False})
    m = shop.medicine(upp=10)
    shop.stock(m)
    assert shop.owner.post("/api/sales", {"items": [item(m, 1, "UNIT")]}).status_code == 400


def test_not_enough_stock(shop):
    m = shop.medicine(upp=10)
    shop.stock(m, packs=1)
    r = shop.owner.post("/api/sales", {"items": [item(m, 2)]})
    assert r.status_code == 400 and "only 10 units" in r.json()["detail"]


def test_stock_reduces_after_sale(shop):
    m = shop.medicine(upp=10)
    shop.stock(m, packs=3)
    shop.sell(items=[item(m, 1), item(m, 5, "UNIT")])
    assert shop.owner.ok("get", f"/api/medicines/{m['id']}")["stock_units"] == 15


def _expired_batch(shop):
    """Expired stock can only exist if it was bought earlier; simulate via an adjustment-free path:
    buy with future expiry, then move the expiry into the past directly in the database."""
    from app.database import SessionLocal
    from app.models import Batch
    m = shop.medicine(upp=10)
    shop.stock(m, batch="EXP1", expiry=days(200))
    db = SessionLocal()
    b = db.query(Batch).filter(Batch.medicine_id == m["id"]).first()
    from datetime import timedelta
    b.expiry_date = TODAY - timedelta(days=3)
    db.commit()
    db.close()
    return m


def test_expired_batch_blocked_by_default(shop):
    m = _expired_batch(shop)
    r = shop.owner.post("/api/sales", {"items": [item(m)]})
    assert r.status_code == 400 and "non-expired" in r.json()["detail"]


def test_expired_batch_alert_when_shop_allows(shop):
    shop.owner.ok("put", "/api/shops/current", {"block_expired_sale": False})
    m = _expired_batch(shop)
    r = shop.owner.post("/api/sales", {"items": [item(m)]})
    assert r.status_code == 409 and r.json()["detail"].startswith("EXPIRED_ALERT")
    s = shop.sell(items=[item(m)], allow_expired=True)
    assert s["expired_items_sold"] is True and s["warnings"]
    assert shop.owner.ok("get", "/api/reports/audit?action=EXPIRED_SOLD")


# ------------------------------------------------------------- prescription rules
def test_schedule_h_needs_patient_doctor_and_rx_confirmation(shop):
    m = shop.medicine(schedule="H")
    shop.stock(m)
    r = shop.pharmacist.post("/api/sales", {"items": [item(m)]})
    assert r.status_code == 400 and "Patient name" in r.json()["detail"]
    r = shop.pharmacist.post("/api/sales", {"items": [item(m)], "customer_name": "Ravi"})
    assert "Doctor name" in r.json()["detail"]
    r = shop.pharmacist.post("/api/sales", {"items": [item(m)], "customer_name": "Ravi", "doctor_name": "Dr Rao"})
    assert "Prescription seen" in r.json()["detail"]
    s = shop.sell(shop.pharmacist, items=[item(m)], customer_name="Ravi", doctor_name="Dr Rao", confirm_rx_checked=True)
    assert s["has_rx_items"] is True and s["pharmacist_name"] == "Pharmacist"


def test_cashier_cannot_bill_rx(shop):
    m = shop.medicine(schedule="H")
    shop.stock(m)
    r = shop.cashier.post("/api/sales", {"items": [item(m)], "customer_name": "A", "doctor_name": "B", "confirm_rx_checked": True})
    assert r.status_code == 403


def test_h1_needs_doctor_address_and_goes_to_register(shop):
    m = shop.medicine(name="Ultracet T", schedule="H1")
    shop.stock(m)
    base = {"items": [item(m)], "customer_name": "Meena", "doctor_name": "Dr Shah", "confirm_rx_checked": True}
    assert shop.owner.post("/api/sales", base).status_code == 400
    s = shop.sell(**base, doctor_address="Clinic Road, Pune")
    reg = shop.owner.ok("get", "/api/reports/h1-register")["rows"]
    row = next(r for r in reg if r["bill_no"] == s["bill_no"])
    assert row["patient_name"] == "Meena" and row["doctor_address"] == "Clinic Road, Pune" and row["medicine_name"] == "Ultracet T"


def test_schedule_x_needs_prescription_scan(shop):
    m = shop.medicine(schedule="X")
    shop.stock(m)
    base = {"items": [item(m)], "customer_name": "P", "doctor_name": "D", "doctor_reg_no": "MMC1", "confirm_rx_checked": True}
    r = shop.owner.post("/api/sales", base)
    assert r.status_code == 400 and "upload the prescription" in r.json()["detail"]
    rx = shop.owner.ok("post", "/api/prescriptions", files={"file": ("rx.png", b"\x89PNG....", "image/png")},
                       data={"patient_name": "P", "doctor_name": "D"})
    s = shop.sell(**{**base, "prescription_id": rx["id"]})
    assert s["prescription_id"] == rx["id"]
    f = shop.owner.get(f"/api/prescriptions/{rx['id']}/file")
    assert f.status_code == 200 and f.content == b"\x89PNG...."
    assert any(r["bill_no"] == s["bill_no"] for r in shop.owner.ok("get", "/api/reports/x-register")["rows"])


def test_prescription_upload_rejects_other_files(shop):
    r = shop.owner.post("/api/prescriptions", files={"file": ("a.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 400


def test_mandatory_scan_setting_for_schedule_h(shop):
    shop.owner.ok("put", "/api/shops/current", {"rx_upload_required_h": True})
    m = shop.medicine(schedule="H")
    shop.stock(m)
    r = shop.owner.post("/api/sales", {"items": [item(m)], "customer_name": "A", "doctor_name": "B", "confirm_rx_checked": True})
    assert r.status_code == 400


# ------------------------------------------------------------- discounts
def test_discount_within_limit_ok(shop):
    m = shop.medicine()
    shop.stock(m, mrp=100)
    s = shop.sell(shop.cashier, items=[item(m, discount_pct=10)])
    assert s["net_amount"] == 90 and s["item_discount"] == 10


def test_discount_above_limit_needs_approval(shop):
    m = shop.medicine()
    shop.stock(m, mrp=100)
    r = shop.cashier.post("/api/sales", {"items": [item(m, discount_pct=20)]})
    assert r.status_code == 403 and r.json()["detail"].startswith("DISCOUNT_APPROVAL_REQUIRED")
    # wrong secret
    r = shop.cashier.post("/api/sales", {"items": [item(m, discount_pct=20)], "approver_username": shop.owner_username,
                                         "approver_secret": "nope"})
    assert r.status_code == 403
    # a pharmacist cannot approve
    users = shop.owner.ok("get", "/api/users")
    ph = next(u for u in users if u["role"] == "PHARMACIST")
    r = shop.cashier.post("/api/sales", {"items": [item(m, discount_pct=20)], "approver_username": ph["username"],
                                         "approver_secret": "Staff@123"})
    assert r.status_code == 403
    # owner approves with password, then with PIN
    s = shop.sell(shop.cashier, items=[item(m, discount_pct=20)], approver_username=shop.owner_username, approver_secret="Owner@123")
    assert s["discount_approved_by"] == "Owner One" and s["net_amount"] == 80
    owner = next(u for u in users if u["role"] == "SHOP_ADMIN")
    shop.owner.ok("put", f"/api/users/{owner['id']}", {"approval_pin": "4321"})
    s = shop.sell(shop.cashier, items=[item(m, discount_pct=20)], approver_username=shop.owner_username, approver_secret="4321")
    assert s["discount_approved_by"]
    assert shop.owner.ok("get", "/api/reports/audit?action=DISCOUNT_APPROVED")


def test_bill_discount_counts_toward_limit(shop):
    m = shop.medicine()
    shop.stock(m, mrp=100)
    assert shop.cashier.post("/api/sales", {"items": [item(m)], "bill_discount": 15}).status_code == 403


def test_staff_without_discount_permission(shop):
    users = shop.owner.ok("get", "/api/users")
    cashier = next(u for u in users if u["role"] == "CASHIER")
    shop.owner.ok("put", f"/api/users/{cashier['id']}", {"custom_permissions": ["billing", "stock_view"]})
    m = shop.medicine()
    shop.stock(m)
    assert shop.cashier.post("/api/sales", {"items": [item(m, discount_pct=1)]}).status_code == 403


def test_per_user_discount_limit(shop):
    users = shop.owner.ok("get", "/api/users")
    cashier = next(u for u in users if u["role"] == "CASHIER")
    shop.owner.ok("put", f"/api/users/{cashier['id']}", {"max_discount_pct": 25})
    m = shop.medicine()
    shop.stock(m, mrp=100)
    assert shop.sell(shop.cashier, items=[item(m, discount_pct=20)])["net_amount"] == 80


# ------------------------------------------------------------- bill date lock
def test_bill_date_locked_by_default(shop):
    m = shop.medicine()
    shop.stock(m)
    r = shop.owner.post("/api/sales", {"items": [item(m)], "bill_date": days(-1)})
    assert r.status_code == 400  # owner has permission but shop allows 0 days back
    r = shop.cashier.post("/api/sales", {"items": [item(m)], "bill_date": days(-1)})
    assert r.status_code == 403
    assert shop.owner.post("/api/sales", {"items": [item(m)], "bill_date": days(1)}).status_code == 400


def test_backdate_within_allowed_days(shop):
    shop.owner.ok("put", "/api/shops/current", {"backdate_days": 2})
    m = shop.medicine()
    shop.stock(m)
    s = shop.sell(items=[item(m)], bill_date=days(-1))
    assert s["bill_date"][:10] in (days(-1), days(-2))  # stored in UTC
    assert shop.owner.post("/api/sales", {"items": [item(m)], "bill_date": days(-3)}).status_code == 400
    assert shop.owner.ok("get", "/api/reports/audit?action=BILL_BACKDATED")


# ------------------------------------------------------------- credit / payment
def test_credit_bill_needs_name_phone_and_collection(shop):
    m = shop.medicine()
    shop.stock(m, mrp=100)
    assert shop.owner.post("/api/sales", {"items": [item(m)], "payment_mode": "CREDIT"}).status_code == 400
    s = shop.sell(items=[item(m)], payment_mode="CREDIT", paid_amount=30, customer_name="Udhaar", customer_phone="9000000001")
    assert s["paid_amount"] == 30
    due = shop.owner.ok("get", "/api/credit/outstanding")
    assert any(d["customer_phone"] == "9000000001" and d["due"] == 70 for d in due)
    assert shop.owner.post("/api/credit/collect", {"sale_id": s["id"], "amount": 80}).status_code == 400
    assert shop.owner.ok("post", "/api/credit/collect", {"sale_id": s["id"], "amount": 70})["due"] == 0


def test_invalid_payment_mode(shop):
    m = shop.medicine()
    shop.stock(m)
    assert shop.owner.post("/api/sales", {"items": [item(m)], "payment_mode": "BITCOIN"}).status_code == 400


def test_customer_and_doctor_remembered(shop):
    m = shop.medicine()
    shop.stock(m)
    shop.sell(items=[item(m)], customer_name="Sita", customer_phone="9111111111", doctor_name="Dr Kale")
    c = shop.owner.ok("get", "/api/customers/by-phone/9111111111")
    assert c["name"] == "Sita" and c["last_bills"]
    assert any(d["name"] == "Dr Kale" for d in shop.owner.ok("get", "/api/doctors"))


# ------------------------------------------------------------- loyalty
def test_loyalty_earn_redeem_and_reverse(make_shop):
    shop = make_shop(loyalty_enabled=True, loyalty_points_per_100=2, loyalty_point_value=1, loyalty_min_redeem=5)
    m = shop.medicine(upp=1)
    shop.stock(m, mrp=500, packs=10)
    s1 = shop.sell(items=[item(m)], customer_name="Loyal", customer_phone="9222222222")
    assert s1["loyalty_earned_points"] == 10 and s1["customer_points"] == 10
    r = shop.owner.post("/api/sales", {"items": [item(m)], "customer_phone": "9222222222", "customer_name": "Loyal", "redeem_points": 3})
    assert r.status_code == 400  # below minimum
    s2 = shop.sell(items=[item(m)], customer_name="Loyal", customer_phone="9222222222", redeem_points=10)
    assert s2["loyalty_discount"] == 10 and s2["net_amount"] == 490
    cust = shop.owner.ok("get", "/api/customers/by-phone/9222222222")
    assert cust["loyalty_points"] == 9.8  # 0 + floor(490/100*2 *100)/100
    shop.owner.ok("post", f"/api/sales/{s2['id']}/cancel", {"reason": "test"})
    assert shop.owner.ok("get", "/api/customers/by-phone/9222222222")["loyalty_points"] == 10  # redeemed back, earned reversed
    ledger = shop.owner.ok("get", f"/api/customers/{cust['id']}/loyalty")
    assert {r["reason"] for r in ledger["rows"]} >= {"EARN", "REDEEM", "RETURN", "ADJUST"}
    assert shop.owner.ok("get", "/api/loyalty/top")[0]["phone"] == "9222222222"


def test_redeem_more_than_balance(make_shop):
    shop = make_shop(loyalty_enabled=True)
    m = shop.medicine(upp=1)
    shop.stock(m, mrp=100)
    shop.sell(items=[item(m)], customer_name="A", customer_phone="9333333333")
    r = shop.owner.post("/api/sales", {"items": [item(m)], "customer_phone": "9333333333", "redeem_points": 999})
    assert r.status_code == 400


# ------------------------------------------------------------- returns / cancel / bill lock
def test_partial_and_full_return_restock(shop):
    m = shop.medicine(upp=10)
    shop.stock(m, packs=2, mrp=100)
    s = shop.sell(items=[item(m, 1)])
    it = s["items"][0]
    r = shop.owner.ok("post", f"/api/sales/{s['id']}/return", {"items": [{"sale_item_id": it["id"], "qty_units": 4}]})
    assert r["return"]["amount"] == 40 and r["sale"]["status"] == "PARTIAL_RETURN"
    assert shop.owner.post(f"/api/sales/{s['id']}/return", {"items": [{"sale_item_id": it["id"], "qty_units": 7}]}).status_code == 400
    r = shop.owner.ok("post", f"/api/sales/{s['id']}/return", {"items": [{"sale_item_id": it["id"], "qty_units": 6}]})
    assert r["sale"]["status"] == "RETURNED"
    assert shop.owner.ok("get", f"/api/medicines/{m['id']}")["stock_units"] == 20


def test_cashier_cannot_return(shop):
    m = shop.medicine()
    shop.stock(m)
    s = shop.sell(items=[item(m)])
    assert shop.cashier.post(f"/api/sales/{s['id']}/return", {"items": [{"sale_item_id": s["items"][0]["id"], "qty_units": 1}]}).status_code == 403


def test_cancel_restocks_and_bill_lock(shop):
    m = shop.medicine(upp=10)
    shop.stock(m, packs=1)
    s = shop.sell(items=[item(m)])
    c = shop.owner.ok("post", f"/api/sales/{s['id']}/cancel", {"reason": "wrong item"})
    assert c["status"] == "CANCELLED"
    assert shop.owner.ok("get", f"/api/medicines/{m['id']}")["stock_units"] == 10
    assert shop.owner.post(f"/api/sales/{s['id']}/cancel", {"reason": "again"}).status_code == 400


def test_bill_lock_hours(shop):
    from datetime import timedelta
    from app.database import SessionLocal
    from app.models import Sale
    m = shop.medicine()
    shop.stock(m)
    s = shop.sell(items=[item(m)])
    db = SessionLocal()
    row = db.get(Sale, s["id"])
    row.bill_date = row.bill_date - timedelta(hours=30)
    db.commit()
    db.close()
    r = shop.owner.post(f"/api/sales/{s['id']}/cancel", {"reason": "late"})
    assert r.status_code == 400 and "locked" in r.json()["detail"]


def test_cancel_needs_permission(shop):
    m = shop.medicine()
    shop.stock(m)
    s = shop.sell(items=[item(m)])
    assert shop.pharmacist.post(f"/api/sales/{s['id']}/cancel", {"reason": "x"}).status_code == 403


# ------------------------------------------------------------- bills list, public link, profit hiding
def test_bills_list_and_search(shop):
    m = shop.medicine()
    shop.stock(m)
    s = shop.sell(items=[item(m)], customer_name="Findme", customer_phone="9444444444")
    assert any(b["id"] == s["id"] for b in shop.owner.ok("get", "/api/sales"))
    assert shop.owner.ok("get", "/api/sales?q=Findme")[0]["id"] == s["id"]


def test_public_bill_link(client, make_shop):
    shop = make_shop(public_base_url="https://bills.example.in/")
    m = shop.medicine()
    shop.stock(m, rate=10)
    s = shop.sell(items=[item(m)], customer_name="Web", customer_phone="9555555555")
    assert s["public_url"].startswith("https://bills.example.in/#/bill/")
    token = s["public_url"].rsplit("/", 1)[1]
    pub = client.get(f"/api/public/bill/{token}").json()
    assert pub["sale"]["bill_no"] == s["bill_no"] and pub["shop"]["gstin"] == "27ABCDE1234F1Z5"
    assert "purchase_rate" not in pub["sale"]["items"][0] and "customer_address" not in pub["sale"]
    assert client.get("/api/public/bill/notavalidtoken123").status_code == 404


def test_cashier_bill_has_no_purchase_rate(shop):
    m = shop.medicine()
    shop.stock(m, rate=10)
    s = shop.sell(shop.cashier, items=[item(m)])
    assert "purchase_rate" not in s["items"][0]
    assert shop.owner.ok("get", f"/api/sales/{s['id']}")["items"][0]["purchase_rate"] == 10


def test_dose_and_refill_saved(shop):
    m = shop.medicine()
    shop.stock(m)
    s = shop.sell(items=[item(m, dose="1-0-1", dose_note="After food", refill_days=30)], customer_name="R", customer_phone="9666666666")
    i = s["items"][0]
    assert (i["dose"], i["dose_note"], i["refill_days"]) == ("1-0-1", "After food", 30)
