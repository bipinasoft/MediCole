"""Customer billing (POS), prescriptions, returns and cancellation.

Prescription rules implemented (Drugs and Cosmetics Rules, 1945 – Rule 65):
* OTC / G          : no prescription details needed.
* Schedule H       : sold only on prescription of a Registered Medical Practitioner ->
                     patient name + doctor name required; scan optional (shop setting can make it mandatory).
* Schedule H1      : as H, plus a separate H1 register (prescriber name & address, patient name,
                     drug, quantity) kept 3 years -> doctor address required; register is auto-generated.
* Schedule X / NDPS: prescription scan is mandatory (prescription copy retained 2 years),
                     doctor name + address + patient name required; separate register auto-generated.
* Expired batches can never be billed (when shop.block_expired_sale is on – default). When the shop turns
  blocking off, billing an expired batch raises an alert on screen and is written to the activity log.
* Rx items can only be billed by users having the rx_sale permission (pharmacist / owner),
  in line with Rule 65(2) – dispensing under supervision of a registered pharmacist.
"""
import base64
import json
import math
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import Ctx, require
from ..models import (Batch, Customer, Doctor, LoyaltyTxn, Medicine, OnlineOrder, Prescription, Sale, SaleItem,
                      SaleReturn, User, uid, utcnow)
from ..security import (P_APPROVE_DISCOUNT, P_BILL_DATE, P_BILLING, P_DISCOUNT, P_RX_SALE, P_SALE_CANCEL,
                        P_SALE_RETURN, P_VIEW_PROFIT, PHARMACIST, has_perm, plan_has, verify_password)
from ..utils import (IST, add_movement, audit, device_code, ist_day_bounds_utc, ist_now, ist_today, money,
                     next_number, to_dict)
from .medicines import RX_SCHEDULES

router = APIRouter(prefix="/api", tags=["billing"])


# ----------------------------------------------------------------- prescriptions
ALLOWED_RX_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


@router.post("/prescriptions")
async def upload_prescription(
    file: UploadFile = File(...),
    patient_name: Optional[str] = Form(None), patient_phone: Optional[str] = Form(None),
    doctor_name: Optional[str] = Form(None), doctor_reg_no: Optional[str] = Form(None),
    doctor_address: Optional[str] = Form(None), rx_date: Optional[date] = Form(None),
    notes: Optional[str] = Form(None),
    ctx: Ctx = Depends(require(P_BILLING)), db: Session = Depends(get_db),
):
    if file.content_type not in ALLOWED_RX_TYPES:
        raise HTTPException(400, "Upload a photo (JPG/PNG) or PDF of the prescription")
    raw = await file.read()
    if len(raw) > settings.MAX_RX_FILE_MB * 1024 * 1024:
        raise HTTPException(400, f"File too large. Max {settings.MAX_RX_FILE_MB} MB")
    rx = Prescription(id=uid(), shop_id=ctx.shop_id, patient_name=patient_name, patient_phone=patient_phone,
                      doctor_name=doctor_name, doctor_reg_no=doctor_reg_no, doctor_address=doctor_address,
                      rx_date=rx_date or ist_today(), file_name=file.filename, mime_type=file.content_type,
                      file_data=base64.b64encode(raw).decode(), notes=notes, user_id=ctx.user.id)
    db.add(rx)
    audit(db, ctx.user, ctx.shop_id, "RX_UPLOAD", "prescription", rx.id, {"patient": patient_name})
    db.commit()
    return to_dict(rx)


@router.get("/prescriptions")
def list_prescriptions(q: Optional[str] = None, ctx: Ctx = Depends(require(P_BILLING)), db: Session = Depends(get_db)):
    stmt = select(Prescription).where(Prescription.shop_id == ctx.shop_id, Prescription.is_deleted == False)  # noqa
    if q:
        stmt = stmt.where(or_(Prescription.patient_name.ilike(f"%{q}%"), Prescription.doctor_name.ilike(f"%{q}%"),
                              Prescription.patient_phone.ilike(f"%{q}%")))
    return [to_dict(r) for r in db.scalars(stmt.order_by(Prescription.created_at.desc()).limit(200)).all()]


@router.get("/prescriptions/{rx_id}/file")
def prescription_file(rx_id: str, ctx: Ctx = Depends(require(P_BILLING)), db: Session = Depends(get_db)):
    rx = db.get(Prescription, rx_id)
    if not rx or rx.shop_id != ctx.shop_id or not rx.file_data:
        raise HTTPException(404, "Prescription not found")
    return Response(base64.b64decode(rx.file_data), media_type=rx.mime_type or "application/octet-stream",
                    headers={"Content-Disposition": f'inline; filename="{rx.file_name or "prescription"}"'})


# ----------------------------------------------------------------- sale


# ----------------------------------------------------------------- sale
class SaleItemIn(BaseModel):
    medicine_id: str
    batch_id: Optional[str] = None  # None = auto pick earliest-expiry batch (FEFO)
    qty: int = Field(gt=0)
    unit_type: str = "PACK"  # PACK (strip/bottle) | UNIT (loose tablet)
    discount_pct: float = Field(default=0, ge=0, le=100)
    dose: Optional[str] = None  # "1-0-1"
    dose_note: Optional[str] = None  # "After food, 5 days"
    refill_days: Optional[int] = Field(default=None, ge=1, le=365)


class SaleIn(BaseModel):
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_address: Optional[str] = None
    customer_gstin: Optional[str] = None
    doctor_id: Optional[str] = None
    doctor_name: Optional[str] = None
    doctor_reg_no: Optional[str] = None
    doctor_address: Optional[str] = None
    prescription_id: Optional[str] = None
    items: List[SaleItemIn]
    bill_discount: float = Field(default=0, ge=0)
    payment_mode: str = "CASH"
    paid_amount: Optional[float] = None
    payment_ref: Optional[str] = None
    notes: Optional[str] = None
    save_customer: bool = True
    confirm_rx_checked: bool = False  # operator ticked "prescription seen"
    bill_date: Optional[date] = None  # back-dating needs permission (bill date is locked by default)
    redeem_points: float = Field(default=0, ge=0)
    approver_username: Optional[str] = None  # discount above limit -> manager approval
    approver_secret: Optional[str] = None  # manager's PIN or password
    online_order_id: Optional[str] = None
    allow_expired: bool = False  # operator confirmed the expired-stock alert (only if shop allows)


def strip_cost(ctx: Ctx, d: dict) -> dict:
    """Hide purchase price / profit from staff without the view_profit permission."""
    if not has_perm(ctx.user, P_VIEW_PROFIT):
        for k in ("purchase_rate", "margin_pct", "stock_value_cost", "value_cost", "profit"):
            d.pop(k, None)
    return d


def public_bill_url(shop, sale) -> Optional[str]:
    if shop.public_base_url and sale.public_token:
        return f"{shop.public_base_url}/#/bill/{sale.public_token}"
    return None


def _sale_payload(db: Session, sale: Sale, ctx: Ctx = None):
    items = db.scalars(select(SaleItem).where(SaleItem.sale_id == sale.id).order_by(SaleItem.created_at)).all()
    returns = db.scalars(select(SaleReturn).where(SaleReturn.sale_id == sale.id)).all()
    shop = ctx.shop if ctx else None
    item_dicts = [to_dict(i) for i in items]
    if ctx:
        item_dicts = [strip_cost(ctx, d) for d in item_dicts]
    return {**to_dict(sale), "items": item_dicts, "returns": [to_dict(r) for r in returns],
            "public_url": public_bill_url(shop, sale) if shop else None}


def _allocate(db: Session, shop, med: Medicine, units: int, batch_id: Optional[str], reserved: dict):
    """Return [(batch, units)] using FEFO, never using expired batches.
    ``reserved`` tracks units already taken by earlier lines of the same bill."""
    today = ist_today()

    def avail(b):
        return b.qty_units - reserved.get(b.id, 0)

    result = _allocate_inner(db, shop, med, units, batch_id, today, avail)
    for b, take in result:
        reserved[b.id] = reserved.get(b.id, 0) + take
    return result


def _allocate_inner(db, shop, med, units, batch_id, today, avail):
    if batch_id:
        b = db.get(Batch, batch_id)
        if not b or b.shop_id != shop.id or b.medicine_id != med.id:
            raise HTTPException(400, f"{med.name}: batch not found")
        if shop.block_expired_sale and b.expiry_date < today:
            raise HTTPException(400, f"{med.name} batch {b.batch_no} is EXPIRED ({b.expiry_date:%d-%m-%Y}). Cannot sell.")
        if avail(b) < units:
            raise HTTPException(400, f"{med.name} batch {b.batch_no}: only {avail(b)} units in stock")
        return [(b, units)]
    stmt = select(Batch).where(Batch.shop_id == shop.id, Batch.medicine_id == med.id, Batch.qty_units > 0,
                               Batch.is_deleted == False)  # noqa: E712
    if shop.block_expired_sale:
        stmt = stmt.where(Batch.expiry_date >= today)
    batches = db.scalars(stmt.order_by(Batch.expiry_date, Batch.created_at)).all()
    available = sum(max(avail(b), 0) for b in batches)
    if available < units:
        raise HTTPException(400, f"{med.name}: only {available} units available (non-expired)")
    out, need = [], units
    for b in batches:
        take = min(max(avail(b), 0), need)
        if take <= 0:
            continue
        out.append((b, take))
        need -= take
        if need == 0:
            break
    return out




def _discount_limit(ctx: Ctx) -> float:
    if not has_perm(ctx.user, P_DISCOUNT):
        return 0.0
    if ctx.user.max_discount_pct is not None:
        return float(ctx.user.max_discount_pct)
    return float(ctx.shop.default_max_discount if ctx.shop.default_max_discount is not None else 10)


def _check_approver(db: Session, ctx: Ctx, username: Optional[str], secret_: Optional[str]) -> User:
    if not username or not secret_:
        raise HTTPException(403, "DISCOUNT_APPROVAL_REQUIRED: Discount is above your limit. "
                                 "Ask the owner/manager to approve with their PIN or password.")
    appr = db.scalar(select(User).where(User.username == username.strip().lower(), User.is_deleted == False))  # noqa
    if not appr or not appr.is_active or not has_perm(appr, P_APPROVE_DISCOUNT):
        raise HTTPException(403, "This user cannot approve discounts")
    if not ctx.is_super and appr.role != "SUPER_ADMIN" and appr.shop_id != ctx.shop.id:
        from ..deps import allowed_shop_ids
        if ctx.shop.id not in allowed_shop_ids(appr):
            raise HTTPException(403, "Approver does not belong to this shop")
    ok = (appr.approval_pin and verify_password(secret_, appr.approval_pin)) or verify_password(secret_, appr.password_hash)
    if not ok:
        raise HTTPException(403, "Wrong approval PIN / password")
    return appr


def _bill_datetime(ctx: Ctx, wanted: Optional[date]) -> datetime:
    """Bill date is locked to today unless the user may back-date (within shop.backdate_days)."""
    now_ist = ist_now()
    if wanted is None or wanted == now_ist.date():
        return utcnow()
    if wanted > now_ist.date():
        raise HTTPException(400, "Bill date cannot be in the future")
    if not has_perm(ctx.user, P_BILL_DATE):
        raise HTTPException(403, "Bill date is locked. You cannot change the bill date.")
    days = (now_ist.date() - wanted).days
    if days > (ctx.shop.backdate_days or 0):
        raise HTTPException(400, f"Bill date can be changed only up to {ctx.shop.backdate_days or 0} day(s) back")
    local = datetime.combine(wanted, now_ist.time().replace(tzinfo=None)).replace(tzinfo=IST)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _find_customer(db: Session, shop_id: str, customer_id: Optional[str], phone: Optional[str]):
    if customer_id:
        c = db.get(Customer, customer_id)
        return c if c and c.shop_id == shop_id else None
    if phone:
        return db.scalar(select(Customer).where(Customer.shop_id == shop_id, Customer.phone == phone,
                                                Customer.is_deleted == False))  # noqa: E712
    return None


@router.post("/sales")
def create_sale(data: SaleIn, ctx: Ctx = Depends(require(P_BILLING)), db: Session = Depends(get_db)):
    shop = ctx.shop
    if not shop:
        raise HTTPException(400, "Select a shop first")
    if not data.items:
        raise HTTPException(400, "Bill is empty. Scan or add a medicine.")
    if data.payment_mode not in ("CASH", "UPI", "CARD", "CREDIT", "MIXED"):
        raise HTTPException(400, "Invalid payment mode")

    warnings = []
    lines, schedules, reserved = [], set(), {}
    if data.payment_mode == "CREDIT" and not (data.customer_name and data.customer_phone):
        raise HTTPException(400, "Customer name and phone are required for credit (udhaar) bills")
    today = ist_today()
    for it in data.items:
        med = db.get(Medicine, it.medicine_id)
        if not med or med.shop_id != shop.id or med.is_deleted:
            raise HTTPException(400, "Medicine not found")
        upp = max(med.units_per_pack or 1, 1)
        if it.unit_type == "UNIT" and upp > 1 and not shop.allow_loose_sale:
            raise HTTPException(400, "Loose sale is turned off for this shop")
        units = it.qty * upp if it.unit_type == "PACK" else it.qty
        for batch, take in _allocate(db, shop, med, units, it.batch_id, reserved):
            lines.append((med, batch, take, it))
            if batch.expiry_date < today:  # only possible when the shop allows expired sale
                warnings.append(f"EXPIRED: {med.name} batch {batch.batch_no} expired on {batch.expiry_date:%d-%m-%Y}")
        schedules.add(med.schedule or "OTC")
    if warnings and not data.allow_expired:
        raise HTTPException(409, "EXPIRED_ALERT: " + "; ".join(warnings) + ". Confirm to bill anyway.")

    # ---- prescription compliance
    rx_needed = schedules & RX_SCHEDULES
    if rx_needed:
        if not has_perm(ctx.user, P_RX_SALE):
            raise HTTPException(403, "Prescription medicines (Schedule H/H1/X) must be billed by a Pharmacist or Owner")
        if not (data.customer_name or "").strip():
            raise HTTPException(400, "Patient name is required for prescription medicines")
        if not (data.doctor_name or "").strip():
            raise HTTPException(400, "Doctor name is required for prescription medicines")
        if rx_needed & {"H1", "X", "NDPS"} and not ((data.doctor_address or "").strip() or (data.doctor_reg_no or "").strip()):
            raise HTTPException(400, "Doctor address / registration no. is required for Schedule H1 / X medicines (register entry)")
        need_scan = bool(rx_needed & {"X", "NDPS"}) or ("H1" in rx_needed and shop.rx_upload_required_h1) or \
            ("H" in rx_needed and shop.rx_upload_required_h)
        if need_scan and not data.prescription_id:
            raise HTTPException(400, "Please scan / upload the prescription for this medicine")
        if data.prescription_id:
            rx = db.get(Prescription, data.prescription_id)
            if not rx or rx.shop_id != shop.id:
                raise HTTPException(400, "Prescription not found")
        elif not data.confirm_rx_checked:
            raise HTTPException(400, "Tick 'Prescription seen' to confirm you checked the doctor's prescription")

    # ---- amounts (MRP is GST-inclusive in India)
    calc, gross, item_disc, after_item, mrp_value = [], 0.0, 0.0, 0.0, 0.0
    max_line_disc = 0.0
    for med, batch, units, it in lines:
        upp = max(med.units_per_pack or 1, 1)
        unit_rate = (batch.sale_rate or batch.mrp) / upp
        line_gross = unit_rate * units
        line_disc = line_gross * (it.discount_pct or 0) / 100
        amount = line_gross - line_disc
        mrp_value += batch.mrp / upp * units
        gross += line_gross
        item_disc += line_disc + (batch.mrp / upp - unit_rate) * units
        after_item += amount
        max_line_disc = max(max_line_disc, it.discount_pct or 0)
        calc.append((med, batch, units, it, unit_rate, amount))

    if data.bill_discount > after_item:
        raise HTTPException(400, "Discount is more than bill amount")

    # ---- discount control
    limit = _discount_limit(ctx)
    manual_disc_amt = (gross - after_item) + data.bill_discount
    disc_pct = (manual_disc_amt / gross * 100) if gross else 0
    approved_by = None
    if (disc_pct > limit + 0.01 or max_line_disc > limit + 0.01) and not ctx.is_super:
        approved_by = _check_approver(db, ctx, data.approver_username, data.approver_secret)

    # ---- loyalty redeem
    customer = _find_customer(db, shop.id, data.customer_id, data.customer_phone)
    loyalty_disc = 0.0
    redeem = float(data.redeem_points or 0)
    if redeem > 0:
        if not (shop.loyalty_enabled and plan_has(shop, "loyalty")):
            raise HTTPException(400, "Loyalty points are not enabled for this shop")
        if not customer:
            raise HTTPException(400, "Select the customer (mobile number) to redeem points")
        if redeem > (customer.loyalty_points or 0) + 1e-6:
            raise HTTPException(400, f"Customer has only {customer.loyalty_points or 0:g} points")
        if redeem < (shop.loyalty_min_redeem or 0):
            raise HTTPException(400, f"Minimum {shop.loyalty_min_redeem} points needed to redeem")
        loyalty_disc = min(redeem * (shop.loyalty_point_value or 1), after_item - data.bill_discount)
        redeem = loyalty_disc / (shop.loyalty_point_value or 1)

    sale = Sale(id=uid(), shop_id=shop.id, device_code=device_code(db), user_id=ctx.user.id, user_name=ctx.user.full_name,
                pharmacist_name=ctx.user.full_name if ctx.user.role == PHARMACIST else shop.pharmacist_name,
                customer_name=(data.customer_name or "").strip() or None, customer_phone=data.customer_phone,
                customer_address=data.customer_address, customer_gstin=(data.customer_gstin or "").strip().upper() or None,
                doctor_name=data.doctor_name, doctor_reg_no=data.doctor_reg_no, doctor_address=data.doctor_address,
                prescription_id=data.prescription_id, has_rx_items=bool(rx_needed), payment_mode=data.payment_mode,
                payment_ref=data.payment_ref, notes=data.notes, bill_date=_bill_datetime(ctx, data.bill_date),
                public_token=secrets.token_urlsafe(12), discount_approved_by=approved_by.full_name if approved_by else None,
                expired_items_sold=bool(warnings), online_order_id=data.online_order_id)
    sale.bill_no = next_number(db, shop.id, sale.device_code, "BILL", shop.invoice_prefix or "INV", Sale, "bill_no")

    total_off = data.bill_discount + loyalty_disc
    factor = (after_item - total_off) / after_item if after_item else 1
    taxable_total = tax_total = 0.0
    for med, batch, units, it, unit_rate, amount in calc:
        gst = batch.gst_rate if batch.gst_rate is not None else (med.gst_rate or 0)
        final = amount * factor
        taxable = final / (1 + gst / 100)
        tax = final - taxable
        taxable_total += taxable
        tax_total += tax
        db.add(SaleItem(shop_id=shop.id, sale_id=sale.id, medicine_id=med.id, batch_id=batch.id,
                        medicine_name=med.name, generic_name=med.generic_name, manufacturer=med.manufacturer,
                        batch_no=batch.batch_no, expiry_date=batch.expiry_date, schedule=med.schedule,
                        hsn_code=med.hsn_code, units_per_pack=max(med.units_per_pack or 1, 1), qty_units=units,
                        mrp=batch.mrp, unit_rate=round(unit_rate, 4), discount_pct=it.discount_pct, gst_rate=gst,
                        taxable_amount=money(taxable), tax_amount=money(tax), amount=money(amount),
                        purchase_rate=batch.purchase_rate, dose=it.dose, dose_note=it.dose_note,
                        refill_days=it.refill_days))
        add_movement(db, ctx.user.id, batch, -units, "SALE", sale.id, sale.bill_no)

    exact = taxable_total + tax_total
    net = round(exact)
    sale.gross_amount = money(mrp_value)
    sale.item_discount = money(item_disc)
    sale.bill_discount = money(data.bill_discount)
    sale.loyalty_discount = money(loyalty_disc)
    sale.loyalty_redeemed_points = round(redeem, 2)
    sale.taxable_amount = money(taxable_total)
    sale.cgst = money(tax_total / 2)
    sale.sgst = money(tax_total / 2)
    sale.round_off = money(net - exact)
    sale.net_amount = float(net)
    if data.payment_mode == "CREDIT":
        sale.paid_amount = money(data.paid_amount or 0)
    else:
        sale.paid_amount = float(net) if data.paid_amount is None else min(money(data.paid_amount), float(net))

    # ---- remember customer / doctor for next time
    if not customer and data.save_customer and data.customer_phone and data.customer_name:
        customer = Customer(id=uid(), shop_id=shop.id, name=data.customer_name, phone=data.customer_phone,
                            address=data.customer_address, loyalty_points=0)
        db.add(customer)
    if customer:
        sale.customer_id = customer.id
        if shop.loyalty_enabled and plan_has(shop, "loyalty"):
            if redeem > 0:
                customer.loyalty_points = round((customer.loyalty_points or 0) - redeem, 2)
                db.add(LoyaltyTxn(shop_id=shop.id, customer_id=customer.id, sale_id=sale.id, points=-round(redeem, 2),
                                  reason="REDEEM"))
            earned = math.floor(net / 100 * (shop.loyalty_points_per_100 or 0) * 100) / 100
            if earned > 0:
                customer.loyalty_points = round((customer.loyalty_points or 0) + earned, 2)
                sale.loyalty_earned_points = earned
                db.add(LoyaltyTxn(shop_id=shop.id, customer_id=customer.id, sale_id=sale.id, points=earned, reason="EARN"))
    if data.doctor_name and not data.doctor_id:
        doc = db.scalar(select(Doctor).where(Doctor.shop_id == shop.id, Doctor.name == data.doctor_name.strip(),
                                             Doctor.is_deleted == False))  # noqa: E712
        if not doc:
            db.add(Doctor(shop_id=shop.id, name=data.doctor_name.strip(), reg_no=data.doctor_reg_no,
                          address=data.doctor_address))
    if data.online_order_id:
        order = db.get(OnlineOrder, data.online_order_id)
        if order and order.shop_id == shop.id:
            order.sale_id = sale.id
            order.status = "READY" if order.status in ("NEW", "ACCEPTED") else order.status

    db.add(sale)
    audit(db, ctx.user, shop.id, "SALE_CREATE", "sale", sale.id, {"bill_no": sale.bill_no, "amount": sale.net_amount})
    if approved_by:
        audit(db, ctx.user, shop.id, "DISCOUNT_APPROVED", "sale", sale.id,
              {"bill_no": sale.bill_no, "discount_pct": round(disc_pct, 2), "approved_by": approved_by.username})
    if warnings:
        audit(db, ctx.user, shop.id, "EXPIRED_SOLD", "sale", sale.id, {"bill_no": sale.bill_no, "items": warnings})
    if data.bill_date and data.bill_date != today:
        audit(db, ctx.user, shop.id, "BILL_BACKDATED", "sale", sale.id, {"bill_no": sale.bill_no, "date": str(data.bill_date)})
    db.commit()
    out = _sale_payload(db, sale, ctx)
    out["warnings"] = warnings
    out["customer_points"] = customer.loyalty_points if customer else None
    if shop.wa_bill_to_customer and sale.customer_phone:
        try:
            from .notify import send_bill_whatsapp
            send_bill_whatsapp(db, shop, sale)
        except Exception:
            pass
    return out


@router.get("/sales")
def list_sales(date_from: Optional[date] = None, date_to: Optional[date] = None, q: Optional[str] = None,
               only_credit: bool = False, ctx: Ctx = Depends(require(P_BILLING)), db: Session = Depends(get_db)):
    stmt = select(Sale).where(Sale.shop_id == ctx.shop_id, Sale.is_deleted == False)  # noqa: E712
    d_from = date_from or ist_today()
    d_to = date_to or d_from
    start, _ = ist_day_bounds_utc(d_from)
    _, end = ist_day_bounds_utc(d_to)
    if not q:
        stmt = stmt.where(Sale.bill_date >= start, Sale.bill_date < end)
    else:
        stmt = stmt.where(or_(Sale.bill_no.ilike(f"%{q}%"), Sale.customer_name.ilike(f"%{q}%"),
                              Sale.customer_phone.ilike(f"%{q}%")))
    if only_credit:
        stmt = stmt.where(Sale.net_amount - Sale.paid_amount > 0.009)
    return [to_dict(s) for s in db.scalars(stmt.order_by(Sale.bill_date.desc()).limit(500)).all()]


@router.get("/sales/{sale_id}")
def get_sale(sale_id: str, ctx: Ctx = Depends(require(P_BILLING)), db: Session = Depends(get_db)):
    sale = db.get(Sale, sale_id)
    if not sale or sale.shop_id != ctx.shop_id:
        raise HTTPException(404, "Bill not found")
    return _sale_payload(db, sale, ctx)


# ----------------------------------------------------------------- returns / cancel
class ReturnItemIn(BaseModel):
    sale_item_id: str
    qty_units: int = Field(gt=0)


class ReturnIn(BaseModel):
    items: List[ReturnItemIn]
    reason: Optional[str] = None
    refund_mode: str = "CASH"


def _reverse_loyalty(db: Session, sale: Sale, fraction: float, restore_redeemed: bool):
    if not sale.customer_id:
        return
    cust = db.get(Customer, sale.customer_id)
    if not cust:
        return
    back = round((sale.loyalty_earned_points or 0) * fraction, 2)
    if back > 0:
        cust.loyalty_points = round((cust.loyalty_points or 0) - back, 2)
        db.add(LoyaltyTxn(shop_id=sale.shop_id, customer_id=cust.id, sale_id=sale.id, points=-back, reason="RETURN"))
    if restore_redeemed and (sale.loyalty_redeemed_points or 0) > 0:
        cust.loyalty_points = round((cust.loyalty_points or 0) + sale.loyalty_redeemed_points, 2)
        db.add(LoyaltyTxn(shop_id=sale.shop_id, customer_id=cust.id, sale_id=sale.id,
                          points=sale.loyalty_redeemed_points, reason="ADJUST"))


@router.post("/sales/{sale_id}/return")
def return_sale(sale_id: str, data: ReturnIn, ctx: Ctx = Depends(require(P_SALE_RETURN)), db: Session = Depends(get_db)):
    sale = db.get(Sale, sale_id)
    if not sale or sale.shop_id != ctx.shop_id:
        raise HTTPException(404, "Bill not found")
    if sale.status in ("CANCELLED", "RETURNED"):
        raise HTTPException(400, f"Bill is already {sale.status.lower()}")
    refund, detail = 0.0, []
    for r in data.items:
        it = db.get(SaleItem, r.sale_item_id)
        if not it or it.sale_id != sale.id:
            raise HTTPException(400, "Item not in this bill")
        if it.returned_units + r.qty_units > it.qty_units:
            raise HTTPException(400, f"{it.medicine_name}: cannot return more than sold")
        per_unit = (it.taxable_amount + it.tax_amount) / it.qty_units
        amt = per_unit * r.qty_units
        refund += amt
        it.returned_units += r.qty_units
        batch = db.get(Batch, it.batch_id)
        add_movement(db, ctx.user.id, batch, r.qty_units, "SALE_RETURN", sale.id, f"Return {sale.bill_no}")
        detail.append({"sale_item_id": it.id, "medicine_name": it.medicine_name, "batch_no": it.batch_no,
                       "qty_units": r.qty_units, "amount": money(amt)})
    items = db.scalars(select(SaleItem).where(SaleItem.sale_id == sale.id)).all()
    sale.status = "RETURNED" if all(i.returned_units >= i.qty_units for i in items) else "PARTIAL_RETURN"
    ret = SaleReturn(id=uid(), shop_id=sale.shop_id, sale_id=sale.id, amount=money(refund), reason=data.reason,
                     items_json=json.dumps(detail), refund_mode=data.refund_mode, user_id=ctx.user.id)
    ret.return_no = next_number(db, sale.shop_id, device_code(db), "RET", "RET", SaleReturn, "return_no")
    db.add(ret)
    if sale.net_amount:
        _reverse_loyalty(db, sale, min(refund / sale.net_amount, 1.0), restore_redeemed=False)
    audit(db, ctx.user, sale.shop_id, "SALE_RETURN", "sale", sale.id, {"refund": money(refund), "items": detail})
    db.commit()
    return {"return": to_dict(ret), "sale": _sale_payload(db, sale, ctx)}


class CancelIn(BaseModel):
    reason: str


@router.post("/sales/{sale_id}/cancel")
def cancel_sale(sale_id: str, data: CancelIn, ctx: Ctx = Depends(require(P_SALE_CANCEL)), db: Session = Depends(get_db)):
    sale = db.get(Sale, sale_id)
    if not sale or sale.shop_id != ctx.shop_id:
        raise HTTPException(404, "Bill not found")
    if sale.status != "COMPLETED":
        raise HTTPException(400, "Only a bill without returns can be cancelled")
    lock_h = ctx.shop.bill_lock_hours if ctx.shop.bill_lock_hours is not None else 24
    if lock_h <= 0:
        start, end = ist_day_bounds_utc(ist_today())
        if not (start <= sale.bill_date < end):
            raise HTTPException(400, "Bill is locked. Only today's bills can be cancelled. Use Return instead.")
    elif utcnow() - sale.bill_date > timedelta(hours=lock_h):
        raise HTTPException(400, f"Bill is locked (older than {lock_h} hours). Use Return instead.")
    for it in db.scalars(select(SaleItem).where(SaleItem.sale_id == sale.id)).all():
        add_movement(db, ctx.user.id, db.get(Batch, it.batch_id), it.qty_units - (it.returned_units or 0),
                     "SALE_RETURN", sale.id, f"Cancel {sale.bill_no}")
    sale.status = "CANCELLED"
    sale.notes = f"Cancelled: {data.reason}"
    _reverse_loyalty(db, sale, 1.0, restore_redeemed=True)
    audit(db, ctx.user, sale.shop_id, "SALE_CANCEL", "sale", sale.id, {"reason": data.reason})
    db.commit()
    return _sale_payload(db, sale, ctx)
