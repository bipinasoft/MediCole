"""Database models.

Design notes
------------
* Every business table uses a UUID string primary key, so records created offline on
  any desktop never clash with records created on the web or another desktop.
* Every business table carries ``shop_id`` (multi-shop / multi-tenant isolation).
* ``updated_at`` is used for last-write-wins conflict resolution during sync.
* ``server_updated_at`` is stamped only by the central server; desktops pull changes
  with ``server_updated_at > last_cursor`` (server clock, so device clocks don't matter).
* ``sync_pending`` marks rows changed on a desktop that still need to be pushed.
* Stock is kept as an append-only ledger (``stock_movements``). ``batches.qty_units``
  is a cached total that is recomputed from the ledger after every sync, so two
  counters selling the same batch offline can never corrupt stock.
* References between tables are plain indexed string columns (no hard FK constraints)
  so rows can arrive in any order during sync; integrity is enforced in the API layer.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, Column, Date, DateTime, Float, Integer, String, Text,
                        UniqueConstraint, Index)

from .database import Base


def uid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SyncMixin:
    id = Column(String(36), primary_key=True, default=uid)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    server_updated_at = Column(DateTime, nullable=True, index=True)
    is_deleted = Column(Boolean, default=False, nullable=False)
    sync_pending = Column(Boolean, default=True, nullable=False, index=True)


# ----------------------------------------------------------------- shops & users
class Shop(SyncMixin, Base):
    __tablename__ = "shops"
    name = Column(String(200), nullable=False)
    code = Column(String(20), unique=True, nullable=False)  # short code used for login/sync
    owner_name = Column(String(150))
    address = Column(String(400))
    city = Column(String(100))
    state = Column(String(100))
    state_code = Column(String(5))  # GST state code e.g. 27 = Maharashtra
    pincode = Column(String(10))
    phone = Column(String(30))
    email = Column(String(150))
    gstin = Column(String(20))
    drug_license_20 = Column(String(60))  # Form 20 retail licence no.
    drug_license_21 = Column(String(60))  # Form 21 retail licence no.
    drug_license_x = Column(String(60))  # Form 20F (Schedule X) if held
    fssai_no = Column(String(30))
    pharmacist_name = Column(String(150))
    pharmacist_reg_no = Column(String(60))  # State Pharmacy Council registration
    invoice_prefix = Column(String(10), default="INV")
    bill_footer = Column(String(400), default="Goods once sold will not be taken back without bill. Get well soon.")
    print_format = Column(String(10), default="thermal")  # thermal (80mm) | a4
    expiry_alert_days = Column(Integer, default=90)  # "warning" window
    near_expiry_days = Column(Integer, default=30)  # "critical" window – sell first
    block_expired_sale = Column(Boolean, default=True)
    rx_upload_required_h = Column(Boolean, default=False)  # optional scan for Schedule H
    rx_upload_required_h1 = Column(Boolean, default=False)  # optional scan for Schedule H1
    allow_loose_sale = Column(Boolean, default=True)
    is_active = Column(Boolean, default=True)
    sync_key = Column(String(64))  # secret used by desktop installs of this shop
    # plan & branding
    plan = Column(String(10), default="PRO")  # FREE | BASIC | PRO
    logo_data = Column(Text)  # data:image/png;base64,... printed on bills
    upi_id = Column(String(80))  # printed as "Pay by UPI" on bills
    public_base_url = Column(String(200))  # e.g. https://billing.myshop.in (for WhatsApp bill links / online orders)
    # staff control
    bill_lock_hours = Column(Integer, default=24)  # cancel allowed only within this time
    backdate_days = Column(Integer, default=0)  # how many days back a bill date may be set (with permission)
    default_max_discount = Column(Float, default=10)  # % a user may give without approval
    # loyalty
    loyalty_enabled = Column(Boolean, default=False)
    loyalty_points_per_100 = Column(Float, default=1)  # points earned per Rs 100 of bill
    loyalty_point_value = Column(Float, default=1)  # Rs value of one point when redeemed
    loyalty_min_redeem = Column(Integer, default=50)
    # online orders
    online_orders_enabled = Column(Boolean, default=False)
    # WhatsApp
    wa_owner_phone = Column(String(20))  # owner's WhatsApp number for daily reports
    wa_daily_collection = Column(Boolean, default=True)
    wa_daily_shortage = Column(Boolean, default=True)
    wa_monthly_expiry = Column(Boolean, default=True)
    wa_weekly_near_expiry = Column(Boolean, default=True)
    wa_bill_to_customer = Column(Boolean, default=False)  # auto-send bill via API after save
    device_count = Column(Integer, default=0)
    subscription_till = Column(Date, nullable=True)


class User(SyncMixin, Base):
    __tablename__ = "users"
    shop_id = Column(String(36), index=True, nullable=True)  # NULL for super admin
    username = Column(String(60), unique=True, nullable=False)
    full_name = Column(String(150), nullable=False)
    phone = Column(String(30))
    email = Column(String(150))
    role = Column(String(20), nullable=False)
    password_hash = Column(String(256), nullable=False)
    is_active = Column(Boolean, default=True)
    last_login = Column(DateTime, nullable=True)
    custom_permissions = Column(Text)  # JSON list; when set it replaces the role's default permissions
    max_discount_pct = Column(Float, nullable=True)  # None = shop default
    extra_shop_ids = Column(Text)  # JSON list of other shops this user (owner) can open
    approval_pin = Column(String(256))  # hashed PIN used to approve discounts at the counter


# ----------------------------------------------------------------- masters
class Supplier(SyncMixin, Base):
    __tablename__ = "suppliers"
    shop_id = Column(String(36), index=True, nullable=False)
    name = Column(String(200), nullable=False)
    contact_person = Column(String(150))
    phone = Column(String(30))
    email = Column(String(150))
    address = Column(String(400))
    gstin = Column(String(20))
    drug_license = Column(String(60))


class Customer(SyncMixin, Base):
    __tablename__ = "customers"
    shop_id = Column(String(36), index=True, nullable=False)
    name = Column(String(150), nullable=False)
    phone = Column(String(30), index=True)
    address = Column(String(400))
    age = Column(String(10))
    gender = Column(String(10))
    notes = Column(String(400))
    loyalty_points = Column(Float, default=0)
    birthday = Column(Date, nullable=True)


class Doctor(SyncMixin, Base):
    __tablename__ = "doctors"
    shop_id = Column(String(36), index=True, nullable=False)
    name = Column(String(150), nullable=False)
    reg_no = Column(String(60))
    qualification = Column(String(100))
    address = Column(String(400))
    phone = Column(String(30))


class Medicine(SyncMixin, Base):
    __tablename__ = "medicines"
    __table_args__ = (Index("ix_medicine_shop_barcode", "shop_id", "barcode"),
                      Index("ix_medicine_shop_name", "shop_id", "name"))
    shop_id = Column(String(36), index=True, nullable=False)
    name = Column(String(200), nullable=False)  # brand name e.g. "Augmentin 625 Duo"
    generic_name = Column(String(300))  # composition e.g. "Amoxicillin 500mg + Clavulanic acid 125mg"
    manufacturer = Column(String(200))
    dosage_form = Column(String(30), default="Tablet")
    strength = Column(String(60))
    schedule = Column(String(10), default="OTC")  # OTC | G | H | H1 | X | NDPS
    hsn_code = Column(String(15), default="3004")
    gst_rate = Column(Float, default=5.0)  # most medicines 5% from 22-Sep-2025
    barcode = Column(String(80))  # EAN/GTIN or shop barcode
    pack_label = Column(String(40), default="Strip")  # Strip / Bottle / Tube / Vial / Box
    units_per_pack = Column(Integer, default=1)  # e.g. 10 tablets per strip
    rack_location = Column(String(40))
    reorder_level = Column(Integer, default=0)  # in packs
    is_cold_chain = Column(Boolean, default=False)  # store 2–8 °C
    is_active = Column(Boolean, default=True)
    notes = Column(String(400))


class Batch(SyncMixin, Base):
    __tablename__ = "batches"
    __table_args__ = (Index("ix_batch_shop_med", "shop_id", "medicine_id"),
                      Index("ix_batch_shop_expiry", "shop_id", "expiry_date"))
    shop_id = Column(String(36), index=True, nullable=False)
    medicine_id = Column(String(36), index=True, nullable=False)
    supplier_id = Column(String(36), nullable=True)
    batch_no = Column(String(60), nullable=False)
    mfg_date = Column(Date, nullable=True)
    expiry_date = Column(Date, nullable=False)
    mrp = Column(Float, nullable=False)  # per pack, GST inclusive
    sale_rate = Column(Float, nullable=True)  # per pack if selling below MRP
    purchase_rate = Column(Float, default=0)  # per pack, excl. GST
    gst_rate = Column(Float, nullable=True)
    qty_units = Column(Integer, default=0)  # cached; source of truth = stock_movements
    serial_barcode = Column(String(120))  # optional GS1 / QR value printed on pack


class StockMovement(SyncMixin, Base):
    __tablename__ = "stock_movements"
    shop_id = Column(String(36), index=True, nullable=False)
    batch_id = Column(String(36), index=True, nullable=False)
    medicine_id = Column(String(36), index=True, nullable=False)
    qty_units = Column(Integer, nullable=False)  # + in, - out
    movement_type = Column(String(25), nullable=False)
    # OPENING | PURCHASE | SALE | SALE_RETURN | PURCHASE_RETURN | ADJUSTMENT | EXPIRY_WRITE_OFF | DAMAGE
    ref_id = Column(String(36), nullable=True)
    note = Column(String(300))
    user_id = Column(String(36))


# ----------------------------------------------------------------- purchases
class Purchase(SyncMixin, Base):
    __tablename__ = "purchases"
    shop_id = Column(String(36), index=True, nullable=False)
    supplier_id = Column(String(36), nullable=True)
    supplier_name = Column(String(200))
    invoice_no = Column(String(60))
    invoice_date = Column(Date)
    taxable_amount = Column(Float, default=0)
    tax_amount = Column(Float, default=0)
    total_amount = Column(Float, default=0)
    paid = Column(Boolean, default=False)
    notes = Column(String(400))
    user_id = Column(String(36))


class PurchaseItem(SyncMixin, Base):
    __tablename__ = "purchase_items"
    shop_id = Column(String(36), index=True, nullable=False)
    purchase_id = Column(String(36), index=True, nullable=False)
    medicine_id = Column(String(36), nullable=False)
    batch_id = Column(String(36), nullable=False)
    medicine_name = Column(String(200))
    batch_no = Column(String(60))
    expiry_date = Column(Date)
    qty_packs = Column(Integer, default=0)
    free_packs = Column(Integer, default=0)
    purchase_rate = Column(Float, default=0)
    mrp = Column(Float, default=0)
    gst_rate = Column(Float, default=12)
    discount_pct = Column(Float, default=0)
    amount = Column(Float, default=0)
    margin_pct = Column(Float)  # (MRP - landing cost) / MRP * 100
    hsn_code = Column(String(15))


# ----------------------------------------------------------------- prescriptions
class Prescription(SyncMixin, Base):
    __tablename__ = "prescriptions"
    shop_id = Column(String(36), index=True, nullable=False)
    patient_name = Column(String(150))
    patient_phone = Column(String(30))
    doctor_name = Column(String(150))
    doctor_reg_no = Column(String(60))
    doctor_address = Column(String(400))
    rx_date = Column(Date, nullable=True)
    file_name = Column(String(200))
    mime_type = Column(String(80))
    file_data = Column(Text)  # base64 (kept in DB so it syncs with the bill)
    notes = Column(String(400))
    user_id = Column(String(36))


# ----------------------------------------------------------------- sales
class Sale(SyncMixin, Base):
    __tablename__ = "sales"
    __table_args__ = (UniqueConstraint("shop_id", "bill_no", name="uq_sale_bill"),
                      Index("ix_sale_shop_date", "shop_id", "bill_date"))
    shop_id = Column(String(36), index=True, nullable=False)
    bill_no = Column(String(40), nullable=False)
    bill_date = Column(DateTime, default=utcnow, nullable=False)
    device_code = Column(String(10))
    customer_id = Column(String(36))
    customer_name = Column(String(150))
    customer_phone = Column(String(30))
    customer_address = Column(String(400))
    customer_gstin = Column(String(20))
    doctor_name = Column(String(150))
    doctor_reg_no = Column(String(60))
    doctor_address = Column(String(400))
    prescription_id = Column(String(36))
    has_rx_items = Column(Boolean, default=False)
    gross_amount = Column(Float, default=0)  # MRP value before discounts
    item_discount = Column(Float, default=0)
    bill_discount = Column(Float, default=0)
    taxable_amount = Column(Float, default=0)
    cgst = Column(Float, default=0)
    sgst = Column(Float, default=0)
    igst = Column(Float, default=0)
    round_off = Column(Float, default=0)
    net_amount = Column(Float, default=0)
    paid_amount = Column(Float, default=0)
    payment_mode = Column(String(15), default="CASH")  # CASH | UPI | CARD | CREDIT | MIXED
    payment_ref = Column(String(80))
    status = Column(String(20), default="COMPLETED")  # COMPLETED | PARTIAL_RETURN | RETURNED | CANCELLED
    pharmacist_name = Column(String(150))
    user_id = Column(String(36))
    user_name = Column(String(150))
    notes = Column(String(400))
    loyalty_redeemed_points = Column(Float, default=0)
    loyalty_discount = Column(Float, default=0)
    loyalty_earned_points = Column(Float, default=0)
    discount_approved_by = Column(String(150))
    public_token = Column(String(40), index=True)  # for the WhatsApp bill link
    online_order_id = Column(String(36))
    expired_items_sold = Column(Boolean, default=False)


class SaleItem(SyncMixin, Base):
    __tablename__ = "sale_items"
    shop_id = Column(String(36), index=True, nullable=False)
    sale_id = Column(String(36), index=True, nullable=False)
    medicine_id = Column(String(36), nullable=False)
    batch_id = Column(String(36), nullable=False)
    medicine_name = Column(String(200))
    generic_name = Column(String(300))
    manufacturer = Column(String(200))
    batch_no = Column(String(60))
    expiry_date = Column(Date)
    schedule = Column(String(10))
    hsn_code = Column(String(15))
    units_per_pack = Column(Integer, default=1)
    qty_units = Column(Integer, nullable=False)
    mrp = Column(Float)  # per pack
    unit_rate = Column(Float)  # per unit, GST inclusive
    discount_pct = Column(Float, default=0)
    gst_rate = Column(Float, default=12)
    taxable_amount = Column(Float, default=0)
    tax_amount = Column(Float, default=0)
    amount = Column(Float, default=0)  # line total incl. GST after item discount
    returned_units = Column(Integer, default=0)
    purchase_rate = Column(Float)  # per pack, for profit reports
    dose = Column(String(60))  # e.g. "1-0-1"
    dose_note = Column(String(120))  # e.g. "After food, 5 days"
    refill_days = Column(Integer)  # days this quantity lasts -> refill reminder


class SaleReturn(SyncMixin, Base):
    __tablename__ = "sale_returns"
    shop_id = Column(String(36), index=True, nullable=False)
    sale_id = Column(String(36), index=True, nullable=False)
    return_no = Column(String(40))
    amount = Column(Float, default=0)
    reason = Column(String(300))
    items_json = Column(Text)
    refund_mode = Column(String(15), default="CASH")
    user_id = Column(String(36))


class Payment(SyncMixin, Base):
    """Collections against credit (udhaar) bills."""
    __tablename__ = "payments"
    shop_id = Column(String(36), index=True, nullable=False)
    customer_id = Column(String(36), index=True)
    sale_id = Column(String(36), index=True)
    amount = Column(Float, default=0)
    mode = Column(String(15), default="CASH")
    note = Column(String(300))
    user_id = Column(String(36))


class AuditLog(SyncMixin, Base):
    __tablename__ = "audit_logs"
    shop_id = Column(String(36), index=True, nullable=True)
    user_id = Column(String(36))
    user_name = Column(String(150))
    action = Column(String(60))
    entity = Column(String(60))
    entity_id = Column(String(36))
    details = Column(Text)


class SupplierReturn(SyncMixin, Base):
    """Expiry / breakage return to the distributor (debit note)."""
    __tablename__ = "supplier_returns"
    shop_id = Column(String(36), index=True, nullable=False)
    supplier_id = Column(String(36), index=True)
    supplier_name = Column(String(200))
    return_no = Column(String(40))
    return_type = Column(String(20), default="EXPIRY")  # EXPIRY | BREAKAGE | OTHER
    items_json = Column(Text)
    amount = Column(Float, default=0)  # at purchase rate
    status = Column(String(15), default="SENT")  # SENT | CREDIT_RECEIVED
    credit_note_no = Column(String(60))
    notes = Column(String(400))
    user_id = Column(String(36))


class PurchaseOrder(SyncMixin, Base):
    __tablename__ = "purchase_orders"
    shop_id = Column(String(36), index=True, nullable=False)
    supplier_id = Column(String(36), index=True)
    supplier_name = Column(String(200))
    po_no = Column(String(40))
    items_json = Column(Text)  # [{medicine_id, name, qty_packs, pack_label, last_rate}]
    status = Column(String(15), default="DRAFT")  # DRAFT | SENT | RECEIVED | CANCELLED
    expected_amount = Column(Float, default=0)
    notes = Column(String(400))
    user_id = Column(String(36))


class Voucher(SyncMixin, Base):
    """Expenses, supplier payments, customer receipts, cash in/out."""
    __tablename__ = "vouchers"
    shop_id = Column(String(36), index=True, nullable=False)
    voucher_no = Column(String(40))
    voucher_date = Column(Date, nullable=False)
    voucher_type = Column(String(15), nullable=False)  # EXPENSE | PAYMENT | RECEIPT | CASH_IN | CASH_OUT
    category = Column(String(60))  # Rent, Salary, Electricity, Supplier payment...
    party_name = Column(String(200))
    supplier_id = Column(String(36))
    customer_id = Column(String(36))
    amount = Column(Float, default=0)
    gst_amount = Column(Float, default=0)
    mode = Column(String(15), default="CASH")
    reference = Column(String(80))
    notes = Column(String(400))
    user_id = Column(String(36))


class LoyaltyTxn(SyncMixin, Base):
    __tablename__ = "loyalty_txns"
    shop_id = Column(String(36), index=True, nullable=False)
    customer_id = Column(String(36), index=True)
    sale_id = Column(String(36))
    points = Column(Float, default=0)  # + earned, - redeemed / reversed
    reason = Column(String(40))  # EARN | REDEEM | RETURN | ADJUST


class OnlineOrder(SyncMixin, Base):
    __tablename__ = "online_orders"
    shop_id = Column(String(36), index=True, nullable=False)
    order_no = Column(String(30))
    customer_name = Column(String(150))
    customer_phone = Column(String(30))
    address = Column(String(400))
    delivery_type = Column(String(15), default="PICKUP")  # PICKUP | DELIVERY
    items_text = Column(Text)  # what the customer typed
    prescription_id = Column(String(36))
    status = Column(String(15), default="NEW")  # NEW | ACCEPTED | READY | DELIVERED | CANCELLED
    sale_id = Column(String(36))
    notes = Column(String(400))


class NotificationLog(SyncMixin, Base):
    __tablename__ = "notification_logs"
    shop_id = Column(String(36), index=True)
    channel = Column(String(15), default="WHATSAPP")
    kind = Column(String(30))  # DAILY_COLLECTION | DAILY_SHORTAGE | MONTHLY_EXPIRY | NEAR_EXPIRY | BILL | TEST
    recipient = Column(String(30))
    status = Column(String(15))  # SENT | FAILED | SKIPPED
    detail = Column(Text)


# ----------------------------------------------------------------- local-only tables (never synced)
class Counter(Base):
    __tablename__ = "counters"
    id = Column(String(120), primary_key=True)  # f"{shop_id}:{device}:{name}:{fy}"
    value = Column(Integer, default=0)


class LocalSetting(Base):
    __tablename__ = "local_settings"
    key = Column(String(80), primary_key=True)
    value = Column(Text)


# Order matters: parents before children.
SYNC_TABLES = [Shop, User, Supplier, Customer, Doctor, Medicine, Batch, Purchase, PurchaseItem,
               Prescription, Sale, SaleItem, SaleReturn, Payment, StockMovement, SupplierReturn, PurchaseOrder,
               Voucher, LoyaltyTxn, OnlineOrder, AuditLog]
# Tables a desktop is allowed to push (shop profile & users are managed online by admins).
PUSHABLE_TABLES = [m for m in SYNC_TABLES if m not in (Shop, User)]
