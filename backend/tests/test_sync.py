"""Offline desktop sync (server side): register device, push offline rows, stock recomputed, pull with cursors."""
import uuid
from datetime import datetime, timezone



def H(shop):
    return {"X-Shop-Id": shop.id, "X-Sync-Key": shop.shop["sync_key"]}


def test_register_device(client, shop):
    r = client.post("/api/sync/register", json={"shop_code": shop.shop["code"], "sync_key": shop.shop["sync_key"]})
    assert r.status_code == 200 and r.json()["device_code"] == "D1"
    r = client.post("/api/sync/register", json={"shop_code": shop.shop["code"], "sync_key": shop.shop["sync_key"]})
    assert r.json()["device_code"] == "D2"
    assert client.post("/api/sync/register", json={"shop_code": shop.shop["code"], "sync_key": "bad"}).status_code == 401


def test_pull_returns_shop_users_and_stock(client, shop):
    m = shop.medicine()
    shop.stock(m)
    r = client.post("/api/sync/pull", json={"cursors": {}}, headers=H(shop)).json()
    ch = r["changes"]
    assert ch["shops"][0]["id"] == shop.id and "sync_key" not in ch["shops"][0]
    assert len(ch["users"]) == 5 and "password_hash" in ch["users"][0]
    assert any(x["id"] == m["id"] for x in ch["medicines"]) and ch["stock_movements"]
    # second pull with cursors returns only the overlap window, not everything again
    again = client.post("/api/sync/pull", json={"cursors": r["cursors"]}, headers=H(shop)).json()
    assert again["has_more"] is False


def test_push_offline_sale_recomputes_stock(client, shop):
    m = shop.medicine(upp=10)
    shop.stock(m, packs=5)
    batch = shop.owner.ok("get", f"/api/medicines/{m['id']}")["batches"][0]
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    sale_id, mv1, mv2 = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    common = {"shop_id": "ignored-server-forces-own-shop", "created_at": now, "updated_at": now, "is_deleted": False}
    payload = {"device_code": "D1", "changes": {
        "sales": [{**common, "id": sale_id, "bill_no": "TP-D1-2627-00001", "bill_date": now, "net_amount": 100,
                   "paid_amount": 100, "payment_mode": "CASH", "status": "COMPLETED", "device_code": "D1"}],
        "stock_movements": [
            {**common, "id": mv1, "batch_id": batch["id"], "medicine_id": m["id"], "qty_units": -10, "movement_type": "SALE", "ref_id": sale_id},
            {**common, "id": mv2, "batch_id": batch["id"], "medicine_id": m["id"], "qty_units": -5, "movement_type": "SALE", "ref_id": sale_id},
        ],
        # a stale cached quantity from the desktop must not win
        "batches": [{**batch, **common, "qty_units": 999, "medicine_id": m["id"], "expiry_date": batch["expiry_date"]}],
    }}
    r = client.post("/api/sync/push", json=payload, headers=H(shop))
    assert r.status_code == 200, r.text
    assert shop.owner.ok("get", f"/api/medicines/{m['id']}")["stock_units"] == 35
    # pushing the same rows again is safe (idempotent)
    client.post("/api/sync/push", json=payload, headers=H(shop))
    assert shop.owner.ok("get", f"/api/medicines/{m['id']}")["stock_units"] == 35
    sale = shop.owner.ok("get", f"/api/sales/{sale_id}")
    assert sale["shop_id"] == shop.id and sale["bill_no"] == "TP-D1-2627-00001"


def test_push_cannot_write_into_another_shop(client, make_shop):
    a, b = make_shop(), make_shop()
    m = a.medicine(name="Shop A med")
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    row = {**m, "name": "Overwritten by B", "updated_at": now}
    client.post("/api/sync/push", json={"changes": {"medicines": [row]}}, headers=H(b))
    assert a.owner.ok("get", f"/api/medicines/{m['id']}")["name"] == "Shop A med"


def test_push_rejects_bad_key_and_shop_user_tables(client, shop):
    assert client.post("/api/sync/push", json={"changes": {}}, headers={"X-Shop-Id": shop.id, "X-Sync-Key": "x"}).status_code == 401
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    r = client.post("/api/sync/push", json={"changes": {"users": [{"id": str(uuid.uuid4()), "username": "hacker", "role": "SUPER_ADMIN",
                                                                    "full_name": "H", "password_hash": "x", "updated_at": now}]}},
                    headers=H(shop))
    assert r.status_code == 200 and "users" not in r.json()["accepted"]


def test_sync_status_on_server(shop):
    st = shop.owner.ok("get", "/api/sync/status")
    assert st["mode"] == "server" and st["linked"] is True


def test_sync_info_public(client):
    i = client.get("/api/sync/info").json()
    assert i["mode"] == "server" and i["needs_setup"] is False
