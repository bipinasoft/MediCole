"""Reports, GST returns (GSTR-1 / 3B / purchase register / bill-wise / date-wise, Excel), profit, vouchers, day book."""
import io

from .conftest import days


def _sales(shop):
    m = shop.medicine(upp=10, gst=5)
    shop.stock(m, mrp=105, rate=50, gst=5)
    s1 = shop.sell(items=[{"medicine_id": m["id"], "qty": 2}])                                   # B2C 210
    s2 = shop.sell(items=[{"medicine_id": m["id"], "qty": 1}], customer_name="Hospital", customer_gstin="27AAACH1234A1Z1")  # B2B 105
    shop.owner.ok("post", f"/api/sales/{s1['id']}/return", {"items": [{"sale_item_id": s1["items"][0]["id"], "qty_units": 10}]})
    return m, s1, s2


def test_sales_report_totals(shop):
    _sales(shop)
    r = shop.owner.ok("get", "/api/reports/sales")
    t = r["totals"]
    assert t["bills"] == 2 and t["net"] == 315 and t["returns"] == 105 and t["cash"] == 315


def test_gstr1_sheets(shop):
    _sales(shop)
    g = shop.owner.ok("get", "/api/gst/gstr1")["sheets"]
    assert g["b2b"]["rows"][0][0] == "27AAACH1234A1Z1" and g["b2b"]["rows"][0][9] == 100
    b2cs = g["b2cs"]["rows"][0]
    assert b2cs[2] == 5 and b2cs[3] == 100 and b2cs[4] == 2.5   # 200 taxable - 100 returned
    hsn = g["hsn"]["rows"][0]
    assert hsn[0] == "3004" and hsn[3] == 20 and hsn[6] == 200   # 30 units sold - 10 returned
    assert g["credit_notes"]["rows"] and g["docs"]["rows"][0][3] == 2


def test_gstr1_excel_download(shop):
    _sales(shop)
    r = shop.owner.get("/api/gst/gstr1?format=xlsx")
    assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"]
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert set(wb.sheetnames) == {"b2b", "b2cs", "hsn", "credit_notes", "docs"}


def test_gstr3b_and_purchase_register(shop):
    _sales(shop)
    g3 = shop.owner.ok("get", "/api/gst/gstr3b")["sheets"]["gstr3b"]["rows"]
    assert g3[0][1] == 200 and g3[2][2] > 0      # outward taxable 300-100, ITC from purchase
    pr = shop.owner.ok("get", "/api/gst/gstr2b")["sheets"]["purchase_register"]["rows"]
    assert pr[0][0] == "27AAAAA0000A1Z5" and pr[0][4] == 500


def test_tax_by_bill_and_date(shop):
    _sales(shop)
    bills = shop.owner.ok("get", "/api/gst/bill-wise")["sheets"]["bill_wise"]["rows"]
    assert len(bills) == 2 and {b[3] for b in bills} == {"", "27AAACH1234A1Z1"}
    daily = shop.owner.ok("get", "/api/gst/date-wise")["sheets"]["date_wise"]["rows"]
    assert daily[0][1] == 2 and daily[0][2] == 300


def test_gst_needs_permission(shop):
    assert shop.cashier.get("/api/gst/gstr1").status_code == 403
    assert shop.users["ACCOUNTANT"].get("/api/gst/gstr1").status_code == 200


def test_profit_report_and_hidden_for_staff(shop):
    _sales(shop)
    p = shop.owner.ok("get", "/api/reports/profit")
    assert p["totals"]["sale"] == 200 and p["totals"]["cost"] == 100 and p["totals"]["profit"] == 100
    assert shop.pharmacist.get("/api/reports/profit").status_code == 403
    v = shop.pharmacist.ok("get", "/api/reports/stock-valuation")
    assert v["total_cost"] is None and "value_cost" not in v["items"][0]


def test_other_reports(shop):
    _sales(shop)
    for path in ("/api/reports/top-selling", "/api/reports/rx-sales", "/api/reports/stock-valuation", "/api/reports/gst"):
        shop.owner.ok("get", path)


def test_activity_report_filters(shop):
    _sales(shop)
    rows = shop.owner.ok("get", f"/api/reports/audit?action=SALE_&date_from={days(0)}&date_to={days(0)}")
    assert rows and all("SALE_" in r["action"] for r in rows)
    assert shop.cashier.get("/api/reports/audit").status_code == 403


def test_expense_vouchers_and_day_book(shop):
    _sales(shop)
    meta = shop.owner.ok("get", "/api/accounts/meta")
    assert "EXPENSE" in meta["types"] and "Rent" in meta["expense_categories"]
    assert shop.owner.post("/api/accounts/vouchers", {"voucher_type": "EXPENSE", "amount": 10}).status_code == 400
    v = shop.owner.ok("post", "/api/accounts/vouchers", {"voucher_type": "EXPENSE", "category": "Electricity", "amount": 1500, "mode": "UPI"})
    assert v["voucher_no"].startswith("V-W-")
    shop.owner.ok("post", "/api/accounts/vouchers", {"voucher_type": "PAYMENT", "supplier_id": shop.supplier["id"],
                                                     "party_name": "Shree Distributors", "amount": 500, "mode": "BANK"})
    lst = shop.owner.ok("get", "/api/accounts/vouchers")
    assert lst["totals"]["EXPENSE"] == 1500 and lst["expense_by_category"]["Electricity"] == 1500
    book = shop.owner.ok("get", "/api/accounts/day-book")
    assert book["expenses"] == 1500 and book["supplier_payments"] == 500 and book["refunds"] == 105
    assert book["by_mode"]["CASH"]["in"] == 315
    shop.owner.ok("delete", f"/api/accounts/vouchers/{v['id']}")
    assert shop.owner.ok("get", "/api/accounts/vouchers")["totals"]["EXPENSE"] == 0
    assert shop.cashier.get("/api/accounts/vouchers").status_code == 403
