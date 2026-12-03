"""Stock-in (purchase entry by scanning), stock register, adjustments, expiry write-off and alerts."""
from datetime import date, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, require
import json

from ..models import (Batch, Medicine, Purchase, PurchaseItem, PurchaseOrder, StockMovement, Supplier, SupplierReturn,
                      uid)
from ..security import P_PURCHASE_ORDER, P_STOCK_ADJUST, P_STOCK_IN, P_STOCK_VIEW, P_VIEW_PROFIT, has_perm
from .billing import strip_cost
from ..utils import device_code, next_number
from ..utils import add_movement, audit, expiry_status, ist_today, money, split_units, to_dict

router = APIRouter(prefix="/api/stock", tags=["stock"])


# ----------------------------------------------------------------- purchase / stock in
class NewMedicineIn(BaseModel):
    name: str
    generic_name: Optional[str] = None
    manufacturer: Optional[str] = None
    pack_label: Optional[str] = "Strip"
    units_per_pack: int = 1
    schedule: Optional[str] = "OTC"
    hsn_code: Optional[str] = "3004"
    gst_rate: Optional[float] = 5
    barcode: Optional[str] = None


def landing_margin(rate, mrp, gst, disc_pct=0, qty=1, free=0):
    """Margin % on MRP after GST, discount and scheme (free qty)."""
    if not mrp:
        return None
    qty = qty or 0
    eff = (rate or 0) * (1 - (disc_pct or 0) / 100) * (1 + (gst or 0) / 100)
    if qty + (free or 0) > 0 and qty > 0:
        eff = eff * qty / (qty + (free or 0))
    return round((mrp - eff) / mrp * 100, 2)


def last_purchase_info(db: Session, shop_id: str, medicine_id: str, exclude_purchase_id: str = None):
    stmt = (select(PurchaseItem).where(PurchaseItem.shop_id == shop_id, PurchaseItem.medicine_id == medicine_id,
                                       PurchaseItem.is_deleted == False)  # noqa: E712
            .order_by(PurchaseItem.created_at.desc()).limit(2))
    for pi in db.scalars(stmt).all():
        if pi.purchase_id != exclude_purchase_id:
            m = pi.margin_pct if pi.margin_pct is not None else landing_margin(
                pi.purchase_rate, pi.mrp, pi.gst_rate, pi.discount_pct, pi.qty_packs, pi.free_packs)
            return {"purchase_rate": pi.purchase_rate, "mrp": pi.mrp, "gst_rate": pi.gst_rate,
                    "free_packs": pi.free_packs, "qty_packs": pi.qty_packs, "margin_pct": m,
                    "date": pi.created_at.isoformat()}
    return None


class PurchaseItemIn(BaseModel):
    medicine_id: Optional[str] = None
    new_medicine: Optional[NewMedicineIn] = None  # create on the fly (bill import)
    hsn_code: Optional[str] = None
    batch_no: str
    expiry_date: date
    mfg_date: Optional[date] = None
    qty_packs: int = Field(ge=0)
    free_packs: int = Field(default=0, ge=0)
    loose_units: int = Field(default=0, ge=0)  # opening stock of a cut strip
    purchase_rate: float = Field(default=0, ge=0)  # per pack, excl. GST
    mrp: float = Field(gt=0)  # per pack
    sale_rate: Optional[float] = None
    gst_rate: Optional[float] = None
    discount_pct: float = 0
    serial_barcode: Optional[str] = None


class PurchaseIn(BaseModel):
    supplier_id: Optional[str] = None
    invoice_no: Optional[str] = None
    invoice_date: Optional[date] = None
    paid: bool = False
    notes: Optional[str] = None
    is_opening_stock: bool = False
    purchase_order_id: Optional[str] = None
    items: List[PurchaseItemIn]


@router.post("/purchases")
def create_purchase(data: PurchaseIn, ctx: Ctx = Depends(require(P_STOCK_IN)), db: Session = Depends(get_db)):
    if not data.items:
        raise HTTPException(400, "Add at least one medicine")
    supplier = db.get(Supplier, data.supplier_id) if data.supplier_id else None
    if data.supplier_id and (not supplier or supplier.shop_id != ctx.shop_id):
        raise HTTPException(400, "Supplier not found")
    if supplier and data.invoice_no and db.scalar(select(Purchase).where(
            Purchase.shop_id == ctx.shop_id, Purchase.supplier_id == supplier.id,
            Purchase.invoice_no == data.invoice_no, Purchase.is_deleted == False)):  # noqa: E712
        raise HTTPException(400, f"Invoice {data.invoice_no} of this supplier is already entered")

    purchase = Purchase(id=uid(), shop_id=ctx.shop_id, supplier_id=data.supplier_id,
                        supplier_name=supplier.name if supplier else ("Opening stock" if data.is_opening_stock else None),
                        invoice_no=data.invoice_no, invoice_date=data.invoice_date or ist_today(),
                        paid=data.paid, notes=data.notes, user_id=ctx.user.id)
    db.add(purchase)
    taxable = tax = 0.0
    warnings = []
    margins = []
    for it in data.items:
        if not it.medicine_id and it.new_medicine:
            nm = it.new_medicine
            med = db.scalar(select(Medicine).where(Medicine.shop_id == ctx.shop_id, Medicine.name == nm.name.strip(),
                                                   Medicine.is_deleted == False))  # noqa: E712
            if not med:
                med = Medicine(id=uid(), shop_id=ctx.shop_id, name=nm.name.strip(), generic_name=nm.generic_name,
                               manufacturer=nm.manufacturer, pack_label=nm.pack_label or "Strip",
                               units_per_pack=max(nm.units_per_pack or 1, 1), schedule=nm.schedule or "OTC",
                               hsn_code=nm.hsn_code or it.hsn_code or "3004",
                               gst_rate=nm.gst_rate if nm.gst_rate is not None else (it.gst_rate or 5),
                               barcode=nm.barcode or None)
                db.add(med)
                db.flush()
            it.medicine_id = med.id
        med = db.get(Medicine, it.medicine_id) if it.medicine_id else None
        if not med or med.shop_id != ctx.shop_id:
            raise HTTPException(400, "Medicine not found")
        if it.expiry_date < ist_today():
            raise HTTPException(400, f"{med.name} batch {it.batch_no} is already expired. Do not take expired stock.")
        if it.sale_rate and it.sale_rate > it.mrp:
            raise HTTPException(400, f"{med.name}: sale rate cannot be more than MRP")
        days_left = (it.expiry_date - ist_today()).days
        if days_left <= 90:
            warnings.append(f"{med.name} batch {it.batch_no} expires in {days_left} days")
        upp = max(med.units_per_pack or 1, 1)
        units = (it.qty_packs + it.free_packs) * upp + it.loose_units
        if units <= 0:
            raise HTTPException(400, f"{med.name}: quantity must be more than zero")
        batch_no = it.batch_no.strip().upper()
        batch = db.scalar(select(Batch).where(Batch.shop_id == ctx.shop_id, Batch.medicine_id == med.id,
                                              Batch.batch_no == batch_no, Batch.is_deleted == False))  # noqa: E712
        gst = it.gst_rate if it.gst_rate is not None else med.gst_rate
        if batch is None:
            batch = Batch(id=uid(), shop_id=ctx.shop_id, medicine_id=med.id, batch_no=batch_no, qty_units=0)
            db.add(batch)
        batch.expiry_date = it.expiry_date
        batch.mfg_date = it.mfg_date or batch.mfg_date
        batch.mrp = it.mrp
        batch.sale_rate = it.sale_rate
        batch.purchase_rate = it.purchase_rate
        batch.gst_rate = gst
        batch.supplier_id = data.supplier_id or batch.supplier_id
        if it.serial_barcode:
            batch.serial_barcode = it.serial_barcode
        line_taxable = it.qty_packs * it.purchase_rate * (1 - (it.discount_pct or 0) / 100)
        line_tax = line_taxable * (gst or 0) / 100
        taxable += line_taxable
        tax += line_tax
        margin = landing_margin(it.purchase_rate, it.mrp, gst, it.discount_pct, it.qty_packs, it.free_packs)
        prev = last_purchase_info(db, ctx.shop_id, med.id)
        margins.append({"medicine_name": med.name, "margin_pct": margin,
                        "previous_margin_pct": prev["margin_pct"] if prev else None,
                        "change": None if not prev or prev["margin_pct"] is None or margin is None
                        else round(margin - prev["margin_pct"], 2)})
        if it.hsn_code and not med.hsn_code:
            med.hsn_code = it.hsn_code
        db.add(PurchaseItem(shop_id=ctx.shop_id, purchase_id=purchase.id, medicine_id=med.id, batch_id=batch.id,
                            medicine_name=med.name, batch_no=batch_no, expiry_date=it.expiry_date,
                            qty_packs=it.qty_packs, free_packs=it.free_packs, purchase_rate=it.purchase_rate,
                            mrp=it.mrp, gst_rate=gst, discount_pct=it.discount_pct, margin_pct=margin,
                            hsn_code=it.hsn_code or med.hsn_code, amount=money(line_taxable + line_tax)))
        add_movement(db, ctx.user.id, batch, units, "OPENING" if data.is_opening_stock else "PURCHASE",
                     purchase.id, f"Inv {data.invoice_no or '-'}")
    purchase.taxable_amount = money(taxable)
    purchase.tax_amount = money(tax)
    purchase.total_amount = money(taxable + tax)
    audit(db, ctx.user, ctx.shop_id, "PURCHASE_CREATE", "purchase", purchase.id,
          {"invoice": data.invoice_no, "items": len(data.items), "total": purchase.total_amount})
    if data.purchase_order_id:
        po = db.get(PurchaseOrder, data.purchase_order_id)
        if po and po.shop_id == ctx.shop_id:
            po.status = "RECEIVED"
    db.commit()
    if not has_perm(ctx.user, P_VIEW_PROFIT):
        margins = []
    return {"purchase": to_dict(purchase), "warnings": warnings, "margins": margins}


@router.get("/purchases")
def list_purchases(date_from: Optional[date] = None, date_to: Optional[date] = None, q: Optional[str] = None,
                   ctx: Ctx = Depends(require(P_STOCK_IN)), db: Session = Depends(get_db)):
    stmt = select(Purchase).where(Purchase.shop_id == ctx.shop_id, Purchase.is_deleted == False)  # noqa: E712
    if date_from:
        stmt = stmt.where(Purchase.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Purchase.invoice_date <= date_to)
    if q:
        stmt = stmt.where(or_(Purchase.invoice_no.ilike(f"%{q}%"), Purchase.supplier_name.ilike(f"%{q}%")))
    return [to_dict(p) for p in db.scalars(stmt.order_by(Purchase.created_at.desc()).limit(300)).all()]


@router.get("/purchases/{purchase_id}")
def get_purchase(purchase_id: str, ctx: Ctx = Depends(require(P_STOCK_IN)), db: Session = Depends(get_db)):
    p = db.get(Purchase, purchase_id)
    if not p or p.shop_id != ctx.shop_id:
        raise HTTPException(404, "Purchase not found")
    items = db.scalars(select(PurchaseItem).where(PurchaseItem.purchase_id == p.id)).all()
    return {**to_dict(p), "items": [to_dict(i) for i in items]}


# ----------------------------------------------------------------- stock register
@router.get("/batches")
def stock_register(q: Optional[str] = None, status: Optional[str] = None, include_zero: bool = False,
                   ctx: Ctx = Depends(require(P_STOCK_VIEW)), db: Session = Depends(get_db)):
    """Balance stock, batch-wise, with expiry status. status = EXPIRED | CRITICAL | WARNING | OK."""
    ctx.shop_id
    shop = ctx.shop
    stmt = (select(Batch, Medicine).join(Medicine, Medicine.id == Batch.medicine_id)
            .where(Batch.shop_id == shop.id, Batch.is_deleted == False))  # noqa: E712
    if not include_zero:
        stmt = stmt.where(Batch.qty_units > 0)
    if q:
        stmt = stmt.where(or_(Medicine.name.ilike(f"%{q}%"), Medicine.generic_name.ilike(f"%{q}%"),
                              Batch.batch_no.ilike(f"%{q}%"), Medicine.barcode == q))
    today = ist_today()
    out = []
    for b, m in db.execute(stmt.order_by(Batch.expiry_date, Medicine.name).limit(2000)).all():
        st = expiry_status(b.expiry_date, shop.near_expiry_days or 30, shop.expiry_alert_days or 90, today)
        if status and st != status:
            continue
        upp = max(m.units_per_pack or 1, 1)
        out.append({
            "batch_id": b.id, "medicine_id": m.id, "medicine_name": m.name, "generic_name": m.generic_name,
            "manufacturer": m.manufacturer, "schedule": m.schedule, "rack_location": m.rack_location,
            "batch_no": b.batch_no, "expiry_date": b.expiry_date.isoformat(), "days_left": (b.expiry_date - today).days,
            "expiry_status": st, "qty_units": b.qty_units, "units_per_pack": upp, "pack_label": m.pack_label,
            "qty_display": split_units(b.qty_units, upp), "mrp": b.mrp, "purchase_rate": b.purchase_rate,
            "stock_value_mrp": money(b.qty_units / upp * b.mrp),
            "stock_value_cost": money(b.qty_units / upp * (b.purchase_rate or 0)),
        })
    return [strip_cost(ctx, r) for r in out]


@router.get("/movements")
def movements(medicine_id: Optional[str] = None, batch_id: Optional[str] = None,
              ctx: Ctx = Depends(require(P_STOCK_VIEW)), db: Session = Depends(get_db)):
    stmt = select(StockMovement).where(StockMovement.shop_id == ctx.shop_id)
    if medicine_id:
        stmt = stmt.where(StockMovement.medicine_id == medicine_id)
    if batch_id:
        stmt = stmt.where(StockMovement.batch_id == batch_id)
    return [to_dict(m) for m in db.scalars(stmt.order_by(StockMovement.created_at.desc()).limit(500)).all()]


# ----------------------------------------------------------------- adjustments
class AdjustIn(BaseModel):
    batch_id: str
    qty_units: int  # + add / - remove
    reason: str  # ADJUSTMENT | DAMAGE | EXPIRY_WRITE_OFF | PURCHASE_RETURN
    note: Optional[str] = None


@router.post("/adjust")
def adjust(data: AdjustIn, ctx: Ctx = Depends(require(P_STOCK_ADJUST)), db: Session = Depends(get_db)):
    if data.reason not in ("ADJUSTMENT", "DAMAGE", "EXPIRY_WRITE_OFF", "PURCHASE_RETURN"):
        raise HTTPException(400, "Invalid reason")
    b = db.get(Batch, data.batch_id)
    if not b or b.shop_id != ctx.shop_id:
        raise HTTPException(404, "Batch not found")
    if data.qty_units == 0:
        raise HTTPException(400, "Quantity cannot be zero")
    if b.qty_units + data.qty_units < 0:
        raise HTTPException(400, f"Only {b.qty_units} units in stock")
    if data.reason != "ADJUSTMENT" and data.qty_units > 0:
        raise HTTPException(400, "This reason can only reduce stock")
    add_movement(db, ctx.user.id, b, data.qty_units, data.reason, None, data.note)
    audit(db, ctx.user, ctx.shop_id, "STOCK_ADJUST", "batch", b.id, data.model_dump())
    db.commit()
    return to_dict(b)


class WriteOffIn(BaseModel):
    batch_ids: List[str]
    reason: str = "EXPIRY_WRITE_OFF"  # or PURCHASE_RETURN (returned to supplier / stockist)
    note: Optional[str] = None


@router.post("/expired/remove")
def remove_expired(data: WriteOffIn, ctx: Ctx = Depends(require(P_STOCK_ADJUST)), db: Session = Depends(get_db)):
    """Take expired batches out of saleable stock (write-off or return to supplier)."""
    if data.reason not in ("EXPIRY_WRITE_OFF", "PURCHASE_RETURN"):
        raise HTTPException(400, "Invalid reason")
    done = 0
    for bid in data.batch_ids:
        b = db.get(Batch, bid)
        if b and b.shop_id == ctx.shop_id and b.qty_units > 0:
            add_movement(db, ctx.user.id, b, -b.qty_units, data.reason, None, data.note)
            done += 1
    audit(db, ctx.user, ctx.shop_id, "EXPIRED_REMOVE", "batch", None, data.model_dump())
    db.commit()
    return {"removed_batches": done}


# ----------------------------------------------------------------- alerts
@router.get("/alerts/expiry")
def expiry_alerts(ctx: Ctx = Depends(require(P_STOCK_VIEW)), db: Session = Depends(get_db)):
    ctx.shop_id
    shop = ctx.shop
    today = ist_today()
    horizon = today + timedelta(days=shop.expiry_alert_days or 90)
    stmt = (select(Batch, Medicine).join(Medicine, Medicine.id == Batch.medicine_id)
            .where(Batch.shop_id == shop.id, Batch.qty_units > 0, Batch.is_deleted == False,  # noqa: E712
                   Batch.expiry_date <= horizon)
            .order_by(Batch.expiry_date))
    groups = {"EXPIRED": [], "CRITICAL": [], "WARNING": []}
    totals = {k: 0.0 for k in groups}
    suppliers = {s_.id: s_ for s_ in db.scalars(select(Supplier).where(Supplier.shop_id == shop.id)).all()}
    for b, m in db.execute(stmt).all():
        st = expiry_status(b.expiry_date, shop.near_expiry_days or 30, shop.expiry_alert_days or 90, today)
        if st not in groups:
            continue
        upp = max(m.units_per_pack or 1, 1)
        value = money(b.qty_units / upp * b.mrp)
        totals[st] += value
        groups[st].append({"batch_id": b.id, "medicine_id": m.id, "medicine_name": m.name, "generic_name": m.generic_name,
                           "batch_no": b.batch_no, "expiry_date": b.expiry_date.isoformat(),
                           "days_left": (b.expiry_date - today).days, "qty_units": b.qty_units,
                           "qty_display": split_units(b.qty_units, upp), "pack_label": m.pack_label,
                           "mrp": b.mrp, "value": value, "rack_location": m.rack_location,
                           "supplier_id": b.supplier_id,
                           "supplier_name": suppliers[b.supplier_id].name if b.supplier_id in suppliers else "Unknown party",
                           "supplier_phone": suppliers[b.supplier_id].phone if b.supplier_id in suppliers else None,
                           "purchase_rate": b.purchase_rate,
                           "value_cost": money(b.qty_units / upp * (b.purchase_rate or 0))})
    for k in groups:
        groups[k] = [strip_cost(ctx, r) for r in groups[k]]
    return {"groups": groups, "totals": {k: money(v) for k, v in totals.items()},
            "near_expiry_days": shop.near_expiry_days, "expiry_alert_days": shop.expiry_alert_days}


@router.get("/alerts/low-stock")
def low_stock(ctx: Ctx = Depends(require(P_STOCK_VIEW)), db: Session = Depends(get_db)):
    today = ist_today()
    stock_sq = (select(Batch.medicine_id, func.sum(Batch.qty_units).label("units"))
                .where(Batch.shop_id == ctx.shop_id, Batch.is_deleted == False, Batch.qty_units > 0,  # noqa: E712
                       Batch.expiry_date >= today)
                .group_by(Batch.medicine_id).subquery())
    stmt = (select(Medicine, func.coalesce(stock_sq.c.units, 0))
            .outerjoin(stock_sq, stock_sq.c.medicine_id == Medicine.id)
            .where(Medicine.shop_id == ctx.shop_id, Medicine.is_deleted == False, Medicine.is_active == True,  # noqa
                   Medicine.reorder_level > 0))
    out = []
    for m, units in db.execute(stmt).all():
        upp = max(m.units_per_pack or 1, 1)
        if units < m.reorder_level * upp:
            out.append({"medicine_id": m.id, "medicine_name": m.name, "manufacturer": m.manufacturer,
                        "stock_units": int(units), "stock_display": split_units(units, upp),
                        "reorder_level": m.reorder_level, "pack_label": m.pack_label,
                        "suggested_order_packs": max(m.reorder_level * 2 - int(units) // upp, 1)})
    return sorted(out, key=lambda r: r["stock_units"])


@router.get("/last-purchase/{medicine_id}")
def last_purchase(medicine_id: str, ctx: Ctx = Depends(require(P_STOCK_IN)), db: Session = Depends(get_db)):
    info = last_purchase_info(db, ctx.shop_id, medicine_id)
    if info and not has_perm(ctx.user, P_VIEW_PROFIT):
        info = {k: v for k, v in info.items() if k in ("mrp", "gst_rate", "date")}
    return info


# ----------------------------------------------------------------- expiry / breakage return to supplier
class ReturnLineIn(BaseModel):
    batch_id: str
    qty_units: Optional[int] = None  # default = full balance


class SupplierReturnIn(BaseModel):
    supplier_id: Optional[str] = None
    return_type: str = "EXPIRY"
    items: List[ReturnLineIn]
    notes: Optional[str] = None


@router.post("/supplier-returns")
def create_supplier_return(data: SupplierReturnIn, ctx: Ctx = Depends(require(P_STOCK_ADJUST)),
                           db: Session = Depends(get_db)):
    if not data.items:
        raise HTTPException(400, "Select batches to return")
    sup = db.get(Supplier, data.supplier_id) if data.supplier_id else None
    lines, total = [], 0.0
    ret = SupplierReturn(id=uid(), shop_id=ctx.shop_id, supplier_id=sup.id if sup else None,
                         supplier_name=sup.name if sup else "Unknown party", return_type=data.return_type,
                         notes=data.notes, user_id=ctx.user.id)
    for ln in data.items:
        b = db.get(Batch, ln.batch_id)
        if not b or b.shop_id != ctx.shop_id or b.qty_units <= 0:
            continue
        qty = min(ln.qty_units or b.qty_units, b.qty_units)
        m = db.get(Medicine, b.medicine_id)
        upp = max(m.units_per_pack or 1, 1)
        amt = qty / upp * (b.purchase_rate or 0)
        total += amt
        lines.append({"batch_id": b.id, "medicine_name": m.name, "batch_no": b.batch_no,
                      "expiry_date": b.expiry_date.isoformat(), "qty_units": qty, "units_per_pack": upp,
                      "pack_label": m.pack_label, "purchase_rate": b.purchase_rate, "mrp": b.mrp, "amount": money(amt)})
        add_movement(db, ctx.user.id, b, -qty, "PURCHASE_RETURN", ret.id, f"{data.return_type} return")
    if not lines:
        raise HTTPException(400, "Nothing to return (no stock in selected batches)")
    ret.items_json = json.dumps(lines)
    ret.amount = money(total)
    ret.return_no = next_number(db, ctx.shop_id, device_code(db), "DN", "DN", SupplierReturn, "return_no")
    db.add(ret)
    audit(db, ctx.user, ctx.shop_id, "SUPPLIER_RETURN", "supplier_return", ret.id,
          {"supplier": ret.supplier_name, "amount": ret.amount, "items": len(lines)})
    db.commit()
    return {**to_dict(ret), "items": lines, "supplier_phone": sup.phone if sup else None}


@router.get("/supplier-returns")
def list_supplier_returns(ctx: Ctx = Depends(require(P_STOCK_ADJUST)), db: Session = Depends(get_db)):
    rows = db.scalars(select(SupplierReturn).where(SupplierReturn.shop_id == ctx.shop_id)
                      .order_by(SupplierReturn.created_at.desc()).limit(300)).all()
    return [{**to_dict(r), "items": json.loads(r.items_json or "[]")} for r in rows]


class CreditNoteIn(BaseModel):
    credit_note_no: Optional[str] = None
    status: str = "CREDIT_RECEIVED"


@router.put("/supplier-returns/{ret_id}")
def update_supplier_return(ret_id: str, data: CreditNoteIn, ctx: Ctx = Depends(require(P_STOCK_ADJUST)),
                           db: Session = Depends(get_db)):
    r = db.get(SupplierReturn, ret_id)
    if not r or r.shop_id != ctx.shop_id:
        raise HTTPException(404, "Not found")
    r.status = data.status
    r.credit_note_no = data.credit_note_no
    db.commit()
    return to_dict(r)


# ----------------------------------------------------------------- purchase orders
class POItem(BaseModel):
    medicine_id: str
    name: Optional[str] = None
    qty_packs: int = Field(gt=0)
    pack_label: Optional[str] = None
    last_rate: Optional[float] = None


class POIn(BaseModel):
    supplier_id: Optional[str] = None
    items: List[POItem] = []
    notes: Optional[str] = None
    status: Optional[str] = None


@router.get("/purchase-orders/suggest")
def suggest_po(ctx: Ctx = Depends(require(P_PURCHASE_ORDER)), db: Session = Depends(get_db)):
    """Reorder list grouped by the supplier who last supplied each medicine."""
    lows = low_stock(ctx, db)
    groups = {}
    for r in lows:
        last = db.scalar(select(Batch).where(Batch.shop_id == ctx.shop_id, Batch.medicine_id == r["medicine_id"],
                                             Batch.supplier_id.isnot(None)).order_by(Batch.created_at.desc()).limit(1))
        sid = last.supplier_id if last else None
        sup = db.get(Supplier, sid) if sid else None
        g = groups.setdefault(sid or "none", {"supplier_id": sid, "supplier_name": sup.name if sup else "No supplier yet",
                                              "supplier_phone": sup.phone if sup else None, "items": []})
        g["items"].append({"medicine_id": r["medicine_id"], "name": r["medicine_name"],
                           "qty_packs": r["suggested_order_packs"], "pack_label": r["pack_label"],
                           "stock_display": r["stock_display"],
                           "last_rate": last.purchase_rate if (last and has_perm(ctx.user, P_VIEW_PROFIT)) else None})
    return list(groups.values())


@router.get("/purchase-orders")
def list_pos(ctx: Ctx = Depends(require(P_PURCHASE_ORDER)), db: Session = Depends(get_db)):
    rows = db.scalars(select(PurchaseOrder).where(PurchaseOrder.shop_id == ctx.shop_id, PurchaseOrder.is_deleted == False)  # noqa
                      .order_by(PurchaseOrder.created_at.desc()).limit(300)).all()
    out = []
    for r in rows:
        sup = db.get(Supplier, r.supplier_id) if r.supplier_id else None
        out.append({**to_dict(r), "items": json.loads(r.items_json or "[]"), "supplier_phone": sup.phone if sup else None})
    return out


def _po_fill(db, ctx, po: PurchaseOrder, data: POIn):
    sup = db.get(Supplier, data.supplier_id) if data.supplier_id else None
    po.supplier_id = sup.id if sup else None
    po.supplier_name = sup.name if sup else None
    items = []
    total = 0.0
    for it in data.items:
        m = db.get(Medicine, it.medicine_id)
        if not m or m.shop_id != ctx.shop_id:
            continue
        items.append({"medicine_id": m.id, "name": m.name, "qty_packs": it.qty_packs,
                      "pack_label": it.pack_label or m.pack_label, "last_rate": it.last_rate})
        total += (it.last_rate or 0) * it.qty_packs
    if not items:
        raise HTTPException(400, "Add at least one medicine")
    po.items_json = json.dumps(items)
    po.expected_amount = money(total)
    po.notes = data.notes


@router.post("/purchase-orders")
def create_po(data: POIn, ctx: Ctx = Depends(require(P_PURCHASE_ORDER)), db: Session = Depends(get_db)):
    po = PurchaseOrder(id=uid(), shop_id=ctx.shop_id, status=data.status or "DRAFT", user_id=ctx.user.id)
    _po_fill(db, ctx, po, data)
    po.po_no = next_number(db, ctx.shop_id, device_code(db), "PO", "PO", PurchaseOrder, "po_no")
    db.add(po)
    audit(db, ctx.user, ctx.shop_id, "PO_CREATE", "purchase_order", po.id, {"supplier": po.supplier_name})
    db.commit()
    return {**to_dict(po), "items": json.loads(po.items_json)}


@router.put("/purchase-orders/{po_id}")
def update_po(po_id: str, data: POIn, ctx: Ctx = Depends(require(P_PURCHASE_ORDER)), db: Session = Depends(get_db)):
    po = db.get(PurchaseOrder, po_id)
    if not po or po.shop_id != ctx.shop_id:
        raise HTTPException(404, "Not found")
    if data.items:
        _po_fill(db, ctx, po, data)
    if data.status:
        if data.status not in ("DRAFT", "SENT", "RECEIVED", "CANCELLED"):
            raise HTTPException(400, "Invalid status")
        po.status = data.status
    db.commit()
    return {**to_dict(po), "items": json.loads(po.items_json or "[]")}
