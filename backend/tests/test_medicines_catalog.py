"""Medicine master, search by name/salt/barcode, ready list, CSV import, shop barcodes."""

from .conftest import days


def test_create_and_search_by_name_salt_barcode(shop):
    m = shop.medicine(name="Dolo 650", generic_name="Paracetamol 650mg", barcode="8901234500011")
    shop.stock(m)
    assert shop.owner.ok("get", "/api/medicines/search?q=dolo")[0]["id"] == m["id"]
    assert any(x["id"] == m["id"] for x in shop.owner.ok("get", "/api/medicines/search?q=paracetamol"))
    card = shop.owner.ok("get", "/api/medicines/barcode/8901234500011")
    assert card["id"] == m["id"] and card["stock_units"] == 100 and card["batches"][0]["batch_no"] == "B1"


def test_gtin14_barcode_matches_ean13(shop):
    m = shop.medicine(barcode="8901234500028")
    assert shop.owner.ok("get", "/api/medicines/barcode/08901234500028")["id"] == m["id"]


def test_unknown_barcode_404(shop):
    assert shop.owner.get("/api/medicines/barcode/1111111111111").status_code == 404


def test_duplicate_barcode_rejected(shop):
    shop.medicine(barcode="8900000000001")
    r = shop.owner.post("/api/medicines", {"name": "Other", "barcode": "8900000000001"})
    assert r.status_code == 400


def test_invalid_schedule_and_gst(shop):
    assert shop.owner.post("/api/medicines", {"name": "X", "schedule": "Z"}).status_code == 400
    assert shop.owner.post("/api/medicines", {"name": "X", "gst_rate": 7}).status_code == 400


def test_default_gst_is_5_percent(shop):
    m = shop.owner.ok("post", "/api/medicines", {"name": "Plain Med"})
    assert m["gst_rate"] == 5


def test_cannot_delete_medicine_with_stock(shop):
    m = shop.medicine()
    shop.stock(m)
    assert shop.owner.delete(f"/api/medicines/{m['id']}").status_code == 400
    m2 = shop.medicine()
    assert shop.owner.delete(f"/api/medicines/{m2['id']}").status_code == 200


def test_shops_cannot_see_each_others_medicines(make_shop):
    a, b = make_shop(), make_shop()
    m = a.medicine(name="Secret Med")
    assert b.owner.get(f"/api/medicines/{m['id']}").status_code == 404
    assert b.owner.ok("get", "/api/medicines/search?q=Secret") == []


def test_cashier_does_not_see_purchase_rate(shop):
    m = shop.medicine()
    shop.stock(m, rate=55)
    card = shop.cashier.ok("get", f"/api/medicines/{m['id']}")
    assert "purchase_rate" not in card["batches"][0]
    assert shop.owner.ok("get", f"/api/medicines/{m['id']}")["batches"][0]["purchase_rate"] == 55


def test_ready_medicine_list_import(shop):
    rows = shop.owner.ok("get", "/api/catalog/ready?q=dolo")
    assert rows and rows[0]["name"] == "Dolo 650" and rows[0]["already_added"] is False
    assert shop.owner.ok("post", "/api/catalog/ready/import", {"names": ["Dolo 650", "Pan 40"]})["added"] == 2
    assert shop.owner.ok("post", "/api/catalog/ready/import", {"names": ["Dolo 650"]})["added"] == 0
    pan = shop.owner.ok("get", "/api/medicines/search?q=Pan 40")[0]
    assert pan["schedule"] == "H" and pan["gst_rate"] == 5 and pan["units_per_pack"] == 15


def test_ready_list_has_h1_drugs_marked(shop):
    rows = {r["name"]: r for r in shop.owner.ok("get", "/api/catalog/ready")}
    assert rows["Ultracet"]["schedule"] == "H1" and rows["Taxim-O 200"]["schedule"] == "H1"
    assert len(rows) >= 70


def test_csv_import_medicines_with_opening_stock(shop):
    csv = ("Name,Composition,Company,Schedule,GST,HSN,Barcode,Units per pack,Rack,Reorder level,Batch,Expiry,Qty,MRP,Purchase rate\n"
           f"Import Med A,Cetirizine 10mg,Cipla,H,5,3004,8907777000011,10,A1,5,IMP1,11/{(int(days(800)[2:4]))},3,40,25\n"
           "Import Med B,ORS,FDC,OTC,5,3004,,1,B2,0,,,,,\n"
           "Bad Row,X,Y,OTC,5,3004,,1,,,,,5,,\n")
    r = shop.owner.ok("post", "/api/catalog/import-medicines", files={"file": ("meds.csv", csv.encode(), "text/csv")})
    assert r["created"] == 3 and r["stock_rows"] == 1 and len(r["errors"]) == 1
    a = shop.owner.ok("get", "/api/medicines/barcode/8907777000011")
    assert a["stock_units"] == 30 and a["schedule"] == "H" and a["rack_location"] == "A1"


def test_import_template_download(client):
    r = client.get("/api/catalog/import-template")
    assert r.status_code == 200 and r.text.startswith("Name,")


def test_assign_shop_barcodes_valid_ean13(shop):
    m = shop.medicine(barcode=None)
    assert shop.owner.ok("post", "/api/catalog/assign-barcodes", {"medicine_ids": [m["id"]]})["assigned"] == 1
    code = shop.owner.ok("get", f"/api/medicines/{m['id']}")["barcode"]
    assert len(code) == 13 and code.startswith("2")
    digits = [int(d) for d in code]
    assert (sum(d * (3 if i % 2 else 1) for i, d in enumerate(digits[:12])) + digits[12]) % 10 == 0
    assert shop.owner.ok("get", f"/api/medicines/barcode/{code}")["id"] == m["id"]
