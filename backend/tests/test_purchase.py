"""Purchase entry, distributor bill import, margin compare, purchase orders & reorder."""
from .conftest import days


def test_purchase_adds_stock_with_free_qty(shop):
    m = shop.medicine(upp=10)
    r = shop.stock(m, packs=5, free=1, rate=20, mrp=30, gst=5)
    assert r["purchase"]["taxable_amount"] == 100 and r["purchase"]["tax_amount"] == 5 and r["purchase"]["total_amount"] == 105
    assert shop.owner.ok("get", f"/api/medicines/{m['id']}")["stock_units"] == 60


def test_same_batch_adds_up(shop):
    m = shop.medicine()
    shop.stock(m, batch="SAME", packs=2)
    shop.stock(m, batch="same", packs=3)
    b = shop.owner.ok("get", f"/api/medicines/{m['id']}")["batches"]
    assert len(b) == 1 and b[0]["qty_units"] == 50


def test_expired_batch_rejected_and_short_expiry_warned(shop):
    m = shop.medicine()
    r = shop.owner.post("/api/stock/purchases", {"supplier_id": shop.supplier["id"], "items": [
        {"medicine_id": m["id"], "batch_no": "OLD", "expiry_date": days(-5), "qty_packs": 1, "mrp": 10}]})
    assert r.status_code == 400
    r = shop.stock(m, batch="SHORT", expiry=days(40))
    assert any("expires in" in w for w in r["warnings"])


def test_duplicate_supplier_invoice_blocked(shop):
    m = shop.medicine()
    shop.stock(m, invoice="INV-1")
    r = shop.owner.post("/api/stock/purchases", {"supplier_id": shop.supplier["id"], "invoice_no": "INV-1", "items": [
        {"medicine_id": m["id"], "batch_no": "X", "expiry_date": days(300), "qty_packs": 1, "mrp": 10}]})
    assert r.status_code == 400


def test_sale_rate_above_mrp_rejected(shop):
    m = shop.medicine()
    r = shop.owner.post("/api/stock/purchases", {"supplier_id": shop.supplier["id"], "items": [
        {"medicine_id": m["id"], "batch_no": "X", "expiry_date": days(300), "qty_packs": 1, "mrp": 10, "sale_rate": 12}]})
    assert r.status_code == 400


def test_margin_up_down_vs_last_purchase(shop):
    m = shop.medicine()
    first = shop.stock(m, rate=60, mrp=100, gst=5)
    assert first["margins"][0]["previous_margin_pct"] is None
    second = shop.stock(m, batch="B2", rate=50, mrp=100, gst=5)
    mg = second["margins"][0]
    assert mg["margin_pct"] == 47.5 and mg["previous_margin_pct"] == 37.0 and mg["change"] == 10.5
    last = shop.owner.ok("get", f"/api/stock/last-purchase/{m['id']}")
    assert last["purchase_rate"] == 50


def test_margin_hidden_without_view_profit(shop):
    m = shop.medicine()
    r = shop.pharmacist.ok("post", "/api/stock/purchases", {"supplier_id": shop.supplier["id"], "items": [
        {"medicine_id": m["id"], "batch_no": "P1", "expiry_date": days(300), "qty_packs": 1, "mrp": 10, "purchase_rate": 5}]})
    assert r["margins"] == []
    assert "purchase_rate" not in (shop.pharmacist.ok("get", f"/api/stock/last-purchase/{m['id']}") or {})


def test_new_medicine_created_from_bill_row(shop):
    r = shop.owner.ok("post", "/api/stock/purchases", {"supplier_id": shop.supplier["id"], "items": [
        {"new_medicine": {"name": "Brand New Tab", "units_per_pack": 15, "gst_rate": 5}, "batch_no": "N1",
         "expiry_date": days(500), "qty_packs": 2, "mrp": 45, "purchase_rate": 30}]})
    assert r["purchase"]["total_amount"] > 0
    m = shop.owner.ok("get", "/api/medicines/search?q=Brand New")[0]
    assert m["units_per_pack"] == 15 and m["stock_units"] == 30


def test_purchase_import_csv_matches_medicines(shop):
    m = shop.medicine(name="Dolo 650 Tab", upp=15)
    shop.stock(m, rate=22, mrp=33)
    csv = ("Item Name,Pack,Batch No.,Exp.,Qty,Free,MRP,PTR,Disc%,GST%,HSN\n"
           "DOLO 650 TAB,15'S,DL24,11/28,10,1,33.00,21.00,0,5,30049099\n"
           "BRAND NEW SYRUP,100ML,BN1,03/28,2,0,120,80,0,5,30049099\n"
           "Total,,,,,,,,,,\n")
    r = shop.owner.ok("post", "/api/purchase-import/parse", files={"file": ("bill.csv", csv.encode(), "text/csv")},
                      data={"supplier_id": shop.supplier["id"]})
    assert r["source"] == "csv" and len(r["rows"]) == 2
    dolo, new = r["rows"]
    assert dolo["match"]["medicine_id"] == m["id"] and dolo["batch_no"] == "DL24" and dolo["expiry"] == "2028-11-30"
    assert dolo["free"] == 1 and dolo["ptr"] == 21 and dolo["previous_ptr"] == 22
    assert dolo["margin_pct"] > dolo["previous_margin_pct"]  # cheaper this time -> margin up
    assert new["match"] is None and new["units_per_pack"] == 1


def test_purchase_import_photo_needs_ai(shop):
    r = shop.owner.post("/api/purchase-import/parse", files={"file": ("bill.jpg", b"\xff\xd8\xff", "image/jpeg")})
    assert r.status_code == 400 and "AI" in r.json()["detail"]


def test_purchase_import_capabilities(shop):
    caps = shop.owner.ok("get", "/api/purchase-import/capabilities")
    assert caps["csv"] and caps["pdf"] and caps["photo"] is False


def test_purchase_orders_from_reorder_list(shop):
    m = shop.medicine(reorder=5, upp=10)
    shop.stock(m, packs=2)  # 20 units < 5 packs * 10
    groups = shop.owner.ok("get", "/api/stock/purchase-orders/suggest")
    g = next(g for g in groups if any(i["medicine_id"] == m["id"] for i in g["items"]))
    assert g["supplier_id"] == shop.supplier["id"]
    item = next(i for i in g["items"] if i["medicine_id"] == m["id"])
    assert item["qty_packs"] == 8
    po = shop.owner.ok("post", "/api/stock/purchase-orders", {"supplier_id": shop.supplier["id"],
                                                             "items": [{"medicine_id": m["id"], "qty_packs": 8}]})
    assert po["po_no"].startswith("PO-W-") and po["status"] == "DRAFT"
    shop.owner.ok("put", f"/api/stock/purchase-orders/{po['id']}", {"status": "SENT"})
    # receiving stock against the PO marks it received
    shop.owner.ok("post", "/api/stock/purchases", {"supplier_id": shop.supplier["id"], "purchase_order_id": po["id"], "items": [
        {"medicine_id": m["id"], "batch_no": "PO1", "expiry_date": days(400), "qty_packs": 8, "mrp": 100, "purchase_rate": 60}]})
    pos = shop.owner.ok("get", "/api/stock/purchase-orders")
    assert next(p for p in pos if p["id"] == po["id"])["status"] == "RECEIVED"


def test_invalid_po_status(shop):
    m = shop.medicine()
    po = shop.owner.ok("post", "/api/stock/purchase-orders", {"items": [{"medicine_id": m["id"], "qty_packs": 1}]})
    assert shop.owner.put(f"/api/stock/purchase-orders/{po['id']}", {"status": "LOST"}).status_code == 400
