"""Create a demo shop with users, medicines and stock (incl. near-expiry batches).

Run:  python -m app.seed_demo
Logins created (password for all: Demo@123):
    owner1 (Shop Admin), pharma1 (Pharmacist), cashier1 (Billing Operator), stock1 (Stock Keeper)
"""
from datetime import timedelta

from sqlalchemy import select

from . import hooks  # noqa: F401
from .database import Base, SessionLocal, engine
from .models import Batch, Medicine, Shop, Supplier, User, uid
from .security import CASHIER, PHARMACIST, SHOP_ADMIN, STOCK_KEEPER, hash_password, new_sync_key
from .utils import add_movement, ist_today

MEDICINES = [
    # name, generic, mfr, form, schedule, gst, barcode, pack, upp, mrp, rate
    ("Dolo 650", "Paracetamol 650mg", "Micro Labs", "Tablet", "OTC", 5, "8901234500011", "Strip", 15, 33.0, 22.0),
    ("Crocin Advance", "Paracetamol 500mg", "GSK", "Tablet", "OTC", 5, "8901234500028", "Strip", 15, 30.5, 21.0),
    ("Augmentin 625 Duo", "Amoxicillin 500mg + Clavulanic Acid 125mg", "GSK", "Tablet", "H", 5, "8901234500035", "Strip", 10, 223.5, 160.0),
    ("Azithral 500", "Azithromycin 500mg", "Alembic", "Tablet", "H", 5, "8901234500042", "Strip", 3, 119.5, 85.0),
    ("Glycomet 500", "Metformin 500mg", "USV", "Tablet", "H", 5, "8901234500059", "Strip", 20, 34.0, 24.0),
    ("Atorva 10", "Atorvastatin 10mg", "Zydus", "Tablet", "H", 5, "8901234500066", "Strip", 15, 98.0, 68.0),
    ("Thyronorm 50", "Thyroxine 50mcg", "Abbott", "Tablet", "H", 5, "8901234500073", "Bottle", 120, 190.0, 140.0),
    ("Ultracet", "Tramadol 37.5mg + Paracetamol 325mg", "Janssen", "Tablet", "H1", 5, "8901234500080", "Strip", 15, 260.0, 190.0),
    ("Benadryl Cough Syrup", "Diphenhydramine", "J&J", "Syrup", "OTC", 5, "8901234500097", "Bottle", 1, 125.0, 90.0),
    ("Volini Gel 30g", "Diclofenac", "Sun Pharma", "Gel", "OTC", 5, "8901234500103", "Tube", 1, 145.0, 105.0),
    ("Pan 40", "Pantoprazole 40mg", "Alkem", "Tablet", "H", 5, "8901234500110", "Strip", 15, 155.0, 110.0),
    ("Clonotril 0.5", "Clonazepam 0.5mg", "Torrent", "Tablet", "H", 5, "8901234500127", "Strip", 10, 45.0, 30.0),
]


def run():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    if db.scalar(select(Shop).where(Shop.code == "DEMO")):
        print("Demo shop already exists")
        return
    shop = Shop(id=uid(), name="Shree Ganesh Medical & General Stores", code="DEMO", owner_name="R. N. Sharma",
                address="Shop 4, Station Road", city="Pune", state="Maharashtra", state_code="27", pincode="411001",
                phone="9876543210", gstin="27ABCDE1234F1Z5", drug_license_20="MH-PZ1-123456",
                drug_license_21="MH-PZ1-123457", pharmacist_name="Anita Patil", pharmacist_reg_no="MSPC-45678",
                invoice_prefix="RNM", sync_key=new_sync_key(), loyalty_enabled=True, online_orders_enabled=True,
                upi_id="shreeganesh@upi", wa_owner_phone="9876543210", plan="PRO")
    db.add(shop)
    for uname, name, role in [("owner1", "R. N. Sharma", SHOP_ADMIN), ("pharma1", "Anita Patil", PHARMACIST),
                              ("cashier1", "Rahul Counter", CASHIER), ("stock1", "Suresh Stock", STOCK_KEEPER)]:
        db.add(User(shop_id=shop.id, username=uname, full_name=name, role=role, password_hash=hash_password("Demo@123")))
    sup = Supplier(id=uid(), shop_id=shop.id, name="Shree Pharma Distributors", phone="9822000000",
                   gstin="27AAAAA0000A1Z5", drug_license="MH-PZ2-99999")
    db.add(sup)
    today = ist_today()
    expiries = [-10, 20, 60, 200, 400, 25, 700, 15, 300, 45, 500, 365]
    for i, (n, g, mf, form, sch, gst, bc, pack, upp, mrp, rate) in enumerate(MEDICINES):
        m = Medicine(id=uid(), shop_id=shop.id, name=n, generic_name=g, manufacturer=mf, dosage_form=form, schedule=sch,
                     gst_rate=gst, barcode=bc, pack_label=pack, units_per_pack=upp, reorder_level=5,
                     hsn_code="3004", rack_location=f"R{i % 4 + 1}-S{i % 3 + 1}")
        db.add(m)
        for j, extra in enumerate([0, 240]):
            b = Batch(id=uid(), shop_id=shop.id, medicine_id=m.id, supplier_id=sup.id, batch_no=f"B{i:02d}{j}X",
                      expiry_date=today + timedelta(days=expiries[i] + extra), mrp=mrp, purchase_rate=rate,
                      gst_rate=gst, qty_units=0)
            db.add(b)
            add_movement(db, None, b, upp * (8 if j == 0 else 20), "OPENING", None, "Demo opening stock")
    db.commit()
    print("Demo shop created. Logins: owner1 / pharma1 / cashier1 / stock1  (password Demo@123)")


if __name__ == "__main__":
    run()
