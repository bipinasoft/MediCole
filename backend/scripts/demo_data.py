"""MediCole demo data – fills a running MediCole with realistic dummy pharmacies, stock and a week of billing.

Usage (backend must be running):
    python scripts/demo_data.py --base http://127.0.0.1:8000 --all
    python scripts/demo_data.py --base http://127.0.0.1:8000 --vendors        # only Arogya + Care Plus
    python scripts/demo_data.py --base ... --week GANESH --db ../backend/rnmedical.db
--db (optional, SQLite only) back-dates bills over the last 6 days and makes one batch expired,
so the dashboard trend and expiry alerts look like a shop that has been running for a week.

All names, GSTINs, licence numbers, phone numbers and prices are dummy demo values.
"""
import argparse
import json
import random
import sqlite3
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone

SA = ("superadmin", "Admin@123")
PWD = "Demo@123"


class Api:
    def __init__(self, base, token=None, shop_id=None):
        self.base, self.token, self.shop_id = base.rstrip("/"), token, shop_id

    def call(self, method, path, body=None, files=None, form=None):
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.shop_id:
            headers["X-Shop-Id"] = self.shop_id
        data = None
        if files or form:
            boundary = uuid.uuid4().hex
            parts = []
            for k, v in (form or {}).items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
            for k, (fname, content, mime) in (files or {}).items():
                parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'
                              f'Content-Type: {mime}\r\n\r\n').encode() + content + b"\r\n")
            parts.append(f"--{boundary}--\r\n".encode())
            data = b"".join(parts)
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return json.loads(raw) if raw and r.headers.get("content-type", "").startswith("application/json") else raw
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {path} -> {e.code}: {e.read().decode()[:300]}")

    def get(self, p):
        return self.call("GET", p)

    def post(self, p, b=None, **kw):
        return self.call("POST", p, b if b is not None else ({} if not kw else None), **kw)

    def put(self, p, b):
        return self.call("PUT", p, b)


def login(base, u, p):
    r = Api(base).post("/api/auth/login", {"username": u, "password": p})
    return Api(base, r["token"]), r


def days(n):
    return (date.today() + timedelta(days=n)).isoformat()


VENDORS = [
    {"shop": {"name": "Arogya Pharmacy", "code": "AROGYA", "owner_name": "Kiran Rao", "address": "12, 4th Cross, Jayanagar",
              "city": "Bengaluru", "state": "Karnataka", "pincode": "560041", "phone": "9845011122",
              "gstin": "29AAHFA7712K1Z8", "drug_license_20": "KA-BNG-20B-44521", "drug_license_21": "KA-BNG-21B-44522",
              "pharmacist_name": "Shruthi N", "pharmacist_reg_no": "KSPC-30218", "invoice_prefix": "ARP", "plan": "BASIC",
              "print_format": "thermal", "admin_username": "arogya.owner", "admin_password": PWD, "admin_full_name": "Kiran Rao"},
     "staff": [("shruthi.pharma", "Shruthi N", "PHARMACIST"), ("manju.counter", "Manjunath", "CASHIER")],
     "supplier": {"name": "Karnataka Medi Distributors", "phone": "9880012345", "gstin": "29AABCK1122L1Z4"},
     "meds": ["Dolo 650", "Pan 40", "Azee 500", "Telma 40", "Glycomet 500", "Allegra 120", "Shelcal 500", "Becosules"]},
    {"shop": {"name": "Care Plus Chemists", "code": "CAREPLUS", "owner_name": "Neha Arora", "address": "B-14, Lajpat Nagar II",
              "city": "New Delhi", "state": "Delhi", "pincode": "110024", "phone": "9811022233",
              "gstin": "07AACFC3301M1Z2", "drug_license_20": "DL-SD-20-118845", "drug_license_21": "DL-SD-21-118846",
              "pharmacist_name": "Vikas Mehta", "pharmacist_reg_no": "DPC-77120", "invoice_prefix": "CPC", "plan": "FREE",
              "print_format": "a5", "admin_username": "careplus.owner", "admin_password": PWD, "admin_full_name": "Neha Arora"},
     "staff": [("vikas.pharma", "Vikas Mehta", "PHARMACIST")],
     "supplier": {"name": "Capital Pharma Agencies", "phone": "9810033344", "gstin": "07AABCC4455D1Z9"},
     "meds": ["Crocin Advance", "Omez 20", "Okacet", "Amlong 5", "Thyronorm 50", "Limcee", "Volini Gel 30g"]},
]
PRICES = {  # MRP per pack, PTR per pack (demo values)
    "Dolo 650": (33.6, 24.0), "Pan 40": (155, 105), "Azee 500": (119.5, 84), "Telma 40": (233, 160),
    "Glycomet 500": (34, 23), "Allegra 120": (215, 150), "Shelcal 500": (118, 80), "Becosules": (48, 32),
    "Crocin Advance": (30.5, 21), "Omez 20": (61, 42), "Okacet": (19, 12.5), "Amlong 5": (42, 29),
    "Thyronorm 50": (190, 135), "Limcee": (25, 17), "Volini Gel 30g": (145, 102),
}


def onboard_vendor(base, sa, v):
    existing = [s for s in sa.get("/api/shops") if s["code"] == v["shop"]["code"]]
    if existing:
        print("exists:", v["shop"]["name"])
        return existing[0]
    shop = sa.post("/api/shops", v["shop"])
    owner, _ = login(base, v["shop"]["admin_username"], PWD)
    owner.put("/api/shops/current", {"loyalty_enabled": True, "upi_id": v["shop"]["code"].lower() + "@upi"})
    for un, name, role in v["staff"]:
        owner.post("/api/users", {"username": un, "full_name": name, "role": role, "password": PWD})
    sup = owner.post("/api/suppliers", v["supplier"])
    owner.post("/api/catalog/ready/import", {"names": v["meds"]})
    meds = {m["name"]: m for m in owner.get("/api/medicines?limit=200")["items"]}
    items = []
    for i, n in enumerate(v["meds"]):
        mrp, ptr = PRICES[n]
        items.append({"medicine_id": meds[n]["id"], "batch_no": f"{v['shop']['code'][:2]}{i:02d}{random.randint(100, 999)}",
                      "expiry_date": days(25 if i == 2 else 420 + i * 30), "qty_packs": 12, "free_packs": 1,
                      "purchase_rate": ptr, "mrp": mrp})
    owner.post("/api/stock/purchases", {"supplier_id": sup["id"], "invoice_no": f"INV-{random.randint(1000, 9999)}",
                                        "invoice_date": days(-6), "items": items})
    names = ["Anita", "Suresh", "Farah", "Joseph", "Lakshmi"]
    for k in range(5):
        otc = [n for n in v["meds"] if n in meds and meds[n]["schedule"] == "OTC"]
        pick = random.sample(otc, min(2, len(otc)))
        owner.post("/api/sales", {"items": [{"medicine_id": meds[p]["id"], "qty": 1} for p in pick],
                                  "customer_name": names[k], "customer_phone": f"98{random.randint(10000000, 99999999)}",
                                  "payment_mode": random.choice(["CASH", "UPI", "CASH", "CARD"])})
    print("onboarded:", shop["name"], shop["code"])
    return shop


def vendors(base):
    sa, _ = login(base, *SA)
    return [onboard_vendor(base, sa, v) for v in VENDORS]


# ---------------------------------------------------------------- one week of use for a shop
CUSTOMERS = [("Ravi Kulkarni", "9822001101"), ("Sunita Patil", "9822001102"), ("Imran Shaikh", "9822001103"),
             ("Meera Joshi", "9822001104"), ("Ajay Pawar", "9822001105"), ("Kavita Deshmukh", "9822001106"),
             ("Rohan Gaikwad", "9822001107"), ("Fatima Sayyed", "9822001108"), ("Prakash Jadhav", "9822001109"),
             ("Nisha More", "9822001110")]
CHRONIC = ["Glycomet 500", "Telma 40", "Thyronorm 50", "Atorva 10", "Ecosprin 75", "Shelcal 500"]
OTC = ["Dolo 650", "Digene", "Electral", "Volini Gel 30g", "Benadryl Cough Formula", "Becosules", "Combiflam"]
BARCODES = {"Dolo 650": "8901234500011", "Pan 40": "8901234500028", "Augmentin 625 Duo": "8901234500035",
            "Montair LC": "8901234500042", "Shelcal 500": "8901234500059", "Benadryl Cough Formula": "8901234500066",
            "Telma 40": "8901234500073", "Glycomet 500": "8901234500080"}


def week(base, shop_code, owner_user, owner_pwd, db_path=None, pharmacist=None):
    owner, prof = login(base, owner_user, owner_pwd)
    shop = prof["shop"]
    meds = {m["name"]: m for m in owner.get("/api/medicines?limit=500")["items"]}
    for n, bc in BARCODES.items():
        if n in meds and not meds[n].get("barcode"):
            owner.put(f"/api/medicines/{meds[n]['id']}", {"barcode": bc, "reorder_level": 5})
    for n in ("Ultracet", "Alprax 0.25", "Taxim-O 200", "Montair LC", "Thyronorm 50", "Becosules"):
        if n in meds:
            owner.put(f"/api/medicines/{meds[n]['id']}", {"reorder_level": 6})
    # make sure there is an accountant
    if not any(u["username"] == "meera.accounts" for u in owner.get("/api/users")):
        owner.post("/api/users", {"username": "meera.accounts", "full_name": "Meera (Accounts)", "role": "ACCOUNTANT", "password": PWD})
    seller = owner
    if pharmacist:
        seller, _ = login(base, *pharmacist)
    instock = {m["name"]: m for m in owner.get("/api/medicines?limit=500")["items"] if m["stock_units"] > 0}
    sale_ids = []
    random.seed(7)
    for i in range(34):
        name, phone = random.choice(CUSTOMERS)
        lines = []
        pool = [x for x in OTC + CHRONIC if x in instock]
        rx = False
        for n in random.sample(pool, min(len(pool), random.randint(1, 3))):
            m = instock[n]
            rx = rx or m["schedule"] != "OTC"
            loose = m["units_per_pack"] > 5 and random.random() < 0.3
            item = {"medicine_id": m["id"], "qty": random.randint(2, 6) if loose else 1, "unit_type": "UNIT" if loose else "PACK"}
            if n in CHRONIC:
                item.update({"dose": random.choice(["1-0-1", "1-0-0", "0-0-1"]), "dose_note": "After food",
                             "refill_days": random.choice([5, 7, 10, 30])})
            lines.append(item)
        if not lines:
            continue
        body = {"items": lines, "customer_name": name, "customer_phone": phone,
                "payment_mode": random.choice(["CASH", "CASH", "UPI", "UPI", "CARD"])}
        if rx:
            body.update({"doctor_name": random.choice(["Dr. Anil Deshpande", "Dr. Sneha Kale", "Dr. R. Iyer"]),
                         "confirm_rx_checked": True})
        if i % 9 == 4:
            body.update({"payment_mode": "CREDIT", "paid_amount": 0})
        try:
            sale_ids.append(seller.post("/api/sales", body)["id"])
        except RuntimeError as e:
            print("skip sale:", e)
    # prescription (H / H1) sales
    for n, sch_doc in (("Augmentin 625 Duo", None), ("Ultracet", "Deshpande Clinic, FC Road, Pune"),
                       ("Alprax 0.25", "Sahyadri Hospital, Deccan, Pune")):
        if n in instock:
            body = {"items": [{"medicine_id": instock[n]["id"], "qty": 1, "dose": "1-0-1", "dose_note": "After food, 5 days"}],
                    "customer_name": random.choice(CUSTOMERS)[0], "customer_phone": random.choice(CUSTOMERS)[1],
                    "doctor_name": "Dr. Anil Deshpande", "doctor_reg_no": "MMC-2009/04/1187",
                    "doctor_address": sch_doc or "", "confirm_rx_checked": True, "payment_mode": "UPI"}
            try:
                sale_ids.append(seller.post("/api/sales", body)["id"])
            except RuntimeError as e:
                print("skip rx sale:", e)
    # a loyal regular customer with points to redeem
    try:
        ravi = owner.get("/api/customers/by-phone/9822001101")
        if ravi:
            owner.post(f"/api/customers/{ravi['id']}/loyalty", {"points": 150, "reason": "ADJUST"})
    except RuntimeError as e:
        print("loyalty:", e)
    # expenses
    for cat, amt, mode in (("Rent", 18000, "BANK"), ("Electricity", 2140, "UPI"), ("Salary", 12000, "BANK"),
                           ("Tea / Refreshment", 240, "CASH"), ("Transport / Delivery", 450, "CASH")):
        owner.post("/api/accounts/vouchers", {"voucher_type": "EXPENSE", "category": cat, "amount": amt, "mode": mode,
                                              "voucher_date": days(-random.randint(0, 5))})
    # one online order from the public page
    Api(base).post(f"/api/public/shop/{shop['code']}/orders", form={
        "customer_name": "Sneha Kulkarni", "customer_phone": "9922003301",
        "items_text": "Thyronorm 50 – 1 bottle\nShelcal 500 – 2 strips\nDolo 650 – 1 strip",
        "delivery_type": "DELIVERY", "address": "Flat 7, Shanti Apartments, Kothrud, Pune"})
    if db_path:
        _backdate(db_path, shop["id"], sale_ids)
    print(f"week of data for {shop['name']}: {len(sale_ids)} bills")


def _backdate(db_path, shop_id, sale_ids):
    con = sqlite3.connect(db_path, timeout=30)
    cur = con.cursor()
    random.seed(11)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for i, sid in enumerate(sale_ids[:-8]):  # keep the last few bills on today
        d = random.randint(1, 6)
        ts = (now - timedelta(days=d, hours=random.randint(0, 8))).strftime("%Y-%m-%d %H:%M:%S.%f")
        cur.execute("UPDATE sales SET bill_date=? WHERE id=?", (ts, sid))
    # one batch bought months ago that has now expired (shows the 'Expired' alert & expiry return)
    cur.execute("""UPDATE batches SET expiry_date=? WHERE id IN (
                   SELECT b.id FROM batches b JOIN medicines m ON m.id=b.medicine_id
                   WHERE b.shop_id=? AND m.name='Digene' LIMIT 1)""", ((date.today().replace(day=1) - timedelta(days=1)).isoformat(), shop_id))
    con.commit()
    con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--vendors", action="store_true")
    ap.add_argument("--week", metavar="SHOP_CODE")
    ap.add_argument("--owner", default="ganesh.owner")
    ap.add_argument("--password", default="Ganesh@123")
    ap.add_argument("--db")
    ap.add_argument("--all", action="store_true", help="vendors + Shree Ganesh shop with stock + a week of use")
    a = ap.parse_args()
    if a.vendors or a.all:
        vendors(a.base)
    if a.all:
        full_ganesh(a.base)
        week(a.base, "GANESH", "ganesh.owner", "Ganesh@123", a.db)
    elif a.week:
        week(a.base, a.week, a.owner, a.password, a.db)


def full_ganesh(base):
    """Non-video path: create Shree Ganesh with staff, suppliers and both distributor bills."""
    import pathlib
    sa, _ = login(base, *SA)
    if not any(s["code"] == "GANESH" for s in sa.get("/api/shops")):
        sa.post("/api/shops", GANESH_SHOP)
    owner, _ = login(base, "ganesh.owner", "Ganesh@123")
    owner.put("/api/shops/current", GANESH_SETTINGS)
    for un, name, role in (("priya.pharma", "Priya Kulkarni", "PHARMACIST"), ("rahul.counter", "Rahul Shinde", "CASHIER")):
        try:
            owner.post("/api/users", {"username": un, "full_name": name, "role": role, "password": PWD})
        except RuntimeError:
            pass
    owner.post("/api/catalog/ready/import", {})
    files = pathlib.Path(__file__).resolve().parent / "demo_files"
    for sup, fname in (({"name": "Shree Pharma Distributors", "phone": "9822000000", "gstin": "27AAAAA0000A1Z5"}, "shree-pharma-bill-SP1182.csv"),
                       ({"name": "Mahalaxmi Medical Agencies", "phone": "9822000011", "gstin": "27AAKFM5521C1Z6"}, "mahalaxmi-agencies-bill-MA0457.csv")):
        s = owner.post("/api/suppliers", sup)
        parsed = owner.post("/api/purchase-import/parse", files={"file": (fname, (files / fname).read_bytes(), "text/csv")},
                            form={"supplier_id": s["id"]})
        items = [{"medicine_id": r["match"]["medicine_id"], "batch_no": r["batch_no"], "expiry_date": r["expiry"],
                  "qty_packs": r["qty"], "free_packs": r["free"], "purchase_rate": r["ptr"], "mrp": r["mrp"],
                  "gst_rate": r["gst"]} for r in parsed["rows"] if r["match"]]
        owner.post("/api/stock/purchases", {"supplier_id": s["id"], "invoice_no": parsed.get("invoice_no") or fname[-10:-4],
                                            "invoice_date": days(-6), "items": items})


GANESH_SHOP = {"name": "Shree Ganesh Medical & General Stores", "code": "GANESH", "owner_name": "Ramesh Nair",
               "address": "Shop 4, Station Road, Shivajinagar", "city": "Pune", "state": "Maharashtra", "pincode": "411005",
               "phone": "9850012345", "gstin": "27AKGPS4821L1Z3", "drug_license_20": "MH-PZ1-20B-123456",
               "drug_license_21": "MH-PZ1-21B-123457", "pharmacist_name": "Priya Kulkarni", "pharmacist_reg_no": "MSPC-45678",
               "invoice_prefix": "SGM", "plan": "PRO", "admin_username": "ganesh.owner", "admin_password": "Ganesh@123",
               "admin_full_name": "Ramesh Nair"}
GANESH_SETTINGS = {"upi_id": "shreeganesh@upi", "loyalty_enabled": True, "online_orders_enabled": True,
                   "wa_owner_phone": "9850012345", "bill_footer": "Thank you! Get well soon. Medicines once sold are taken back only with bill within 7 days."}

if __name__ == "__main__":
    main()
