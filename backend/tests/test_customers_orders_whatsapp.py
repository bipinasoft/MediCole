"""Customers & suppliers masters, refill reminders, online orders (public page), WhatsApp share & automatic sending."""
from datetime import timedelta

from .conftest import days


def test_party_masters_crud(shop):
    c = shop.owner.ok("post", "/api/customers", {"name": "Ramesh", "phone": "9777777777"})
    shop.owner.ok("put", f"/api/customers/{c['id']}", {"address": "MG Road"})
    assert shop.owner.ok("get", "/api/customers?q=Ram")[0]["address"] == "MG Road"
    d = shop.owner.ok("post", "/api/doctors", {"name": "Dr Iyer", "reg_no": "KMC-1"})
    shop.owner.ok("delete", f"/api/doctors/{d['id']}")
    assert shop.owner.post("/api/suppliers", {"phone": "1"}).status_code == 400
    assert shop.cashier.post("/api/suppliers", {"name": "X"}).status_code == 403


def test_refill_reminders(shop):
    from app.database import SessionLocal
    from app.models import Sale
    m = shop.medicine(name=f"Thyro {shop.tag}")
    shop.stock(m)
    s = shop.sell(items=[{"medicine_id": m["id"], "qty": 1, "refill_days": 30}], customer_name="Kamala", customer_phone="9888888888")
    assert shop.owner.ok("get", "/api/refills") == []  # due in 30 days, outside 7-day window
    db = SessionLocal()
    row = db.get(Sale, s["id"])
    row.bill_date = row.bill_date - timedelta(days=26)
    db.commit()
    db.close()
    r = shop.owner.ok("get", "/api/refills?days_ahead=7")
    assert r[0]["customer_phone"] == "9888888888" and r[0]["days_left"] == 4


def test_online_order_public_flow(client, make_shop):
    shop = make_shop(online_orders_enabled=True)
    code = shop.shop["code"]
    info = client.get(f"/api/public/shop/{code}").json()
    assert info["orders_enabled"] is True and info["name"].startswith("Test Pharmacy")
    assert client.post(f"/api/public/shop/{code}/orders", data={"customer_name": "A", "customer_phone": "12"}).status_code == 400
    r = client.post(f"/api/public/shop/{code}/orders",
                    data={"customer_name": "Online Buyer", "customer_phone": "+91 99999 00001", "items_text": "Dolo 650 x 2",
                          "delivery_type": "DELIVERY", "address": "Flat 2"},
                    files={"file": ("rx.jpg", b"\xff\xd8\xff\xe0", "image/jpeg")})
    assert r.status_code == 200, r.text
    order_no = r.json()["order_no"]
    orders = shop.owner.ok("get", "/api/orders")
    o = next(x for x in orders if x["order_no"] == order_no)
    assert o["customer_phone"] == "9999900001" and o["prescription_id"] and o["status"] == "NEW"
    shop.owner.ok("put", f"/api/orders/{o['id']}", {"status": "ACCEPTED"})
    assert shop.owner.put(f"/api/orders/{o['id']}", {"status": "FLYING"}).status_code == 400
    # bill the order -> order becomes READY
    m = shop.medicine()
    shop.stock(m)
    shop.sell(items=[{"medicine_id": m["id"], "qty": 1}], customer_name="Online Buyer", customer_phone="9999900001",
              online_order_id=o["id"])
    o = next(x for x in shop.owner.ok("get", "/api/orders") if x["id"] == o["id"])
    assert o["status"] == "READY" and o["sale_id"]


def test_online_orders_off_or_unknown_shop(client, shop):
    assert client.post(f"/api/public/shop/{shop.shop['code']}/orders",
                       data={"customer_name": "A", "customer_phone": "9999999999", "items_text": "x"}).status_code == 400
    assert client.get("/api/public/shop/NOSUCHSHOP").status_code == 404


def test_whatsapp_share_texts(shop):
    m = shop.medicine(name=f"Short {shop.tag}", reorder=5)
    shop.stock(m, packs=1, expiry=days(20))
    shop.owner.ok("put", "/api/shops/current", {"wa_owner_phone": "9876543210"})
    for kind, needle in (("DAILY_COLLECTION", "collection"), ("DAILY_SHORTAGE", "shortage"),
                         ("MONTHLY_EXPIRY", "expiry"), ("NEAR_EXPIRY", "Shree Distributors")):
        r = shop.owner.ok("get", f"/api/notify/share/{kind}")
        assert needle in r["text"] and r["owner_phone"] == "919876543210"
    assert shop.owner.get("/api/notify/share/NOPE").status_code == 404


def test_whatsapp_auto_send_without_api_is_skipped_and_logged(shop):
    st = shop.owner.ok("get", "/api/notify/status")
    assert st["configured"] is False
    r = shop.owner.ok("post", "/api/notify/send/DAILY_COLLECTION", {"to": "9876543210"})
    assert r["ok"] is False and "not set up" in r["message"]
    logs = shop.owner.ok("get", "/api/notify/logs")
    assert logs[0]["status"] == "SKIPPED" and logs[0]["kind"] == "DAILY_COLLECTION"


def test_whatsapp_webhook_provider(shop, monkeypatch):
    """With WA_PROVIDER=webhook the report is POSTed to the gateway."""
    import app.routers.notify as notify
    sent = {}
    monkeypatch.setenv("WA_PROVIDER", "webhook")
    monkeypatch.setenv("WA_WEBHOOK_URL", "https://gateway.example/send")
    monkeypatch.setattr(notify, "_post_json", lambda url, body, headers=None, timeout=30: sent.update(url=url, body=body) or {})
    r = shop.owner.ok("post", "/api/notify/send/DAILY_SHORTAGE", {"to": "9876543210"})
    assert r["ok"] is True and sent["url"] == "https://gateway.example/send"
    assert sent["body"]["to"] == "919876543210" and sent["body"]["kind"] == "DAILY_SHORTAGE"


def test_whatsapp_meta_template_payload(shop, monkeypatch):
    import app.routers.notify as notify
    calls = []
    for k, v in {"WA_PROVIDER": "meta", "WA_TOKEN": "t", "WA_PHONE_NUMBER_ID": "123", "WA_TEMPLATE_REPORT": "rn_report"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(notify, "_post_json", lambda url, body, headers=None, timeout=30: calls.append((url, body)) or {})
    r = shop.owner.ok("post", "/api/notify/send/DAILY_COLLECTION", {"to": "9876543210"})
    assert r["ok"] is True
    url, body = calls[0]
    assert url.endswith("/123/messages") and body["type"] == "template" and body["template"]["name"] == "rn_report"
    assert "\n" not in body["template"]["components"][0]["parameters"][0]["text"]


def test_scheduler_sends_due_reports_once(make_shop, monkeypatch):
    import app.routers.notify as notify
    make_shop(wa_owner_phone="9876543210")
    sent = []
    monkeypatch.setenv("WA_PROVIDER", "webhook")
    monkeypatch.setenv("WA_WEBHOOK_URL", "https://gateway.example/send")
    monkeypatch.setattr(notify, "_post_json", lambda url, body, headers=None, timeout=30: sent.append(body["kind"]) or {})
    from datetime import datetime
    from app.utils import IST
    monkeypatch.setattr(notify, "ist_now", lambda: datetime.now(IST).replace(hour=22, minute=0))
    notify.run_due_jobs()
    first = [k for k in sent]
    notify.run_due_jobs()
    assert "DAILY_COLLECTION" in first and "DAILY_SHORTAGE" in first
    assert len(sent) == len(first)  # nothing sent twice the same day
