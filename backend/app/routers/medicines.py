"""Medicine master, barcode lookup and search (used by billing and stock-in)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, get_ctx, require
from ..models import Batch, Medicine, uid
from ..security import P_MEDICINES, P_STOCK_VIEW, P_VIEW_PROFIT, has_perm
from ..utils import audit, expiry_status, ist_today, to_dict

router = APIRouter(prefix="/api/medicines", tags=["medicines"])

SCHEDULES = {
    "OTC": "Over the counter – no prescription needed",
    "G": "Schedule G – sell under medical supervision (caution label)",
    "H": "Schedule H – prescription required (Rx)",
    "H1": "Schedule H1 – prescription required + entry in H1 register (keep 3 years)",
    "X": "Schedule X – prescription in duplicate, retain copy 2 years, separate register",
    "NDPS": "Narcotic / psychotropic (NDPS Act) – prescription + register, strict control",
}
RX_SCHEDULES = {"H", "H1", "X", "NDPS"}
DOSAGE_FORMS = ["Tablet", "Capsule", "Syrup", "Suspension", "Injection", "Ointment", "Cream", "Gel", "Drops",
                "Inhaler", "Powder", "Sachet", "Soap", "Lotion", "Spray", "Device", "Surgical", "Other"]
GST_RATES = [0, 5, 12, 18, 28, 40]  # 5% for most medicines from 22-Sep-2025; 12/28 kept for old stock


class MedicineIn(BaseModel):
    name: Optional[str] = None
    generic_name: Optional[str] = None
    manufacturer: Optional[str] = None
    dosage_form: Optional[str] = None
    strength: Optional[str] = None
    schedule: Optional[str] = None
    hsn_code: Optional[str] = None
    gst_rate: Optional[float] = None
    barcode: Optional[str] = None
    pack_label: Optional[str] = None
    units_per_pack: Optional[int] = None
    rack_location: Optional[str] = None
    reorder_level: Optional[int] = None
    is_cold_chain: Optional[bool] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


@router.get("/meta")
def meta(ctx: Ctx = Depends(get_ctx)):
    return {"schedules": SCHEDULES, "rx_schedules": sorted(RX_SCHEDULES), "dosage_forms": DOSAGE_FORMS,
            "gst_rates": GST_RATES}


def batches_for(db: Session, shop, medicine_id: str, only_in_stock=True):
    q = select(Batch).where(Batch.shop_id == shop.id, Batch.medicine_id == medicine_id, Batch.is_deleted == False)  # noqa
    if only_in_stock:
        q = q.where(Batch.qty_units > 0)
    today = ist_today()
    out = []
    for b in db.scalars(q.order_by(Batch.expiry_date)).all():  # FEFO order: first-expiry-first-out
        out.append(to_dict(b, extra={
            "expiry_status": expiry_status(b.expiry_date, shop.near_expiry_days or 30, shop.expiry_alert_days or 90, today),
            "days_left": (b.expiry_date - today).days if b.expiry_date else None,
        }))
    return out


def hide_cost(ctx, card: dict) -> dict:
    if ctx is not None and not has_perm(ctx.user, P_VIEW_PROFIT):
        for b in card.get("batches") or []:
            b.pop("purchase_rate", None)
    return card


def medicine_card(db: Session, shop, m: Medicine, with_batches=True, ctx=None):
    stock = db.scalar(select(func.coalesce(func.sum(Batch.qty_units), 0)).where(
        Batch.medicine_id == m.id, Batch.is_deleted == False, Batch.qty_units > 0)) or 0  # noqa: E712
    extra = {"stock_units": int(stock), "requires_rx": m.schedule in RX_SCHEDULES,
             "low_stock": (m.reorder_level or 0) > 0 and stock < (m.reorder_level or 0) * max(m.units_per_pack or 1, 1)}
    if with_batches:
        extra["batches"] = batches_for(db, shop, m.id)
    return hide_cost(ctx, to_dict(m, extra=extra))


@router.get("")
def list_medicines(q: Optional[str] = None, schedule: Optional[str] = None, limit: int = 50, offset: int = 0,
                   with_batches: bool = False, ctx: Ctx = Depends(require(P_STOCK_VIEW)), db: Session = Depends(get_db)):
    stmt = select(Medicine).where(Medicine.shop_id == ctx.shop_id, Medicine.is_deleted == False)  # noqa: E712
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Medicine.name.ilike(like), Medicine.generic_name.ilike(like),
                              Medicine.barcode == q.strip(), Medicine.manufacturer.ilike(like)))
    if schedule:
        stmt = stmt.where(Medicine.schedule == schedule)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Medicine.name).limit(min(limit, 500)).offset(offset)).all()
    return {"total": total, "items": [medicine_card(db, ctx.shop, m, with_batches, ctx) for m in rows]}


@router.get("/search")
def quick_search(q: str, ctx: Ctx = Depends(require(P_STOCK_VIEW)), db: Session = Depends(get_db)):
    """Fast type-ahead for the billing screen (name / composition / barcode)."""
    q = q.strip()
    if not q:
        return []
    like = f"{q}%"
    anywhere = f"%{q}%"
    stmt = (select(Medicine).where(Medicine.shop_id == ctx.shop_id, Medicine.is_deleted == False,  # noqa: E712
                                   Medicine.is_active == True,  # noqa: E712
                                   or_(Medicine.name.ilike(like), Medicine.name.ilike(anywhere),
                                       Medicine.generic_name.ilike(anywhere), Medicine.barcode == q))
            .order_by(Medicine.name).limit(15))
    return [medicine_card(db, ctx.shop, m, True, ctx) for m in db.scalars(stmt).all()]


@router.get("/barcode/{code}")
def by_barcode(code: str, ctx: Ctx = Depends(require(P_STOCK_VIEW)), db: Session = Depends(get_db)):
    """Lookup by scanned barcode. Matches medicine barcode (EAN/GTIN) or a batch's printed code."""
    code = code.strip()
    m = db.scalar(select(Medicine).where(Medicine.shop_id == ctx.shop_id, Medicine.barcode == code,
                                         Medicine.is_deleted == False))  # noqa: E712
    batch_id = None
    if not m:
        b = db.scalar(select(Batch).where(Batch.shop_id == ctx.shop_id, Batch.serial_barcode == code,
                                          Batch.is_deleted == False))  # noqa: E712
        if b:
            m = db.get(Medicine, b.medicine_id)
            batch_id = b.id
    if not m:
        # GTIN-14 vs EAN-13: try without leading zero
        if len(code) == 14 and code.startswith("0"):
            return by_barcode(code[1:], ctx, db)
        raise HTTPException(404, "Medicine not found for this barcode")
    card = medicine_card(db, ctx.shop, m, True, ctx)
    card["matched_batch_id"] = batch_id
    return card


@router.get("/{medicine_id}")
def get_medicine(medicine_id: str, ctx: Ctx = Depends(require(P_STOCK_VIEW)), db: Session = Depends(get_db)):
    m = db.get(Medicine, medicine_id)
    if not m or m.shop_id != ctx.shop_id:
        raise HTTPException(404, "Medicine not found")
    card = medicine_card(db, ctx.shop, m, with_batches=False)
    card["batches"] = batches_for(db, ctx.shop, m.id, only_in_stock=False)
    return hide_cost(ctx, card)


def _clean(payload: dict):
    if "schedule" in payload and payload["schedule"] not in SCHEDULES:
        raise HTTPException(400, "Invalid schedule")
    if "units_per_pack" in payload and (payload["units_per_pack"] or 0) < 1:
        payload["units_per_pack"] = 1
    if payload.get("barcode"):
        payload["barcode"] = payload["barcode"].strip()
    if "gst_rate" in payload and payload["gst_rate"] not in GST_RATES:
        raise HTTPException(400, "GST rate must be one of 0, 5, 12, 18, 28, 40")


@router.post("")
def create_medicine(data: MedicineIn, ctx: Ctx = Depends(require(P_MEDICINES)), db: Session = Depends(get_db)):
    payload = data.model_dump(exclude_unset=True)
    if not (payload.get("name") or "").strip():
        raise HTTPException(400, "Medicine name is required")
    _clean(payload)
    if payload.get("barcode") and db.scalar(select(Medicine).where(
            Medicine.shop_id == ctx.shop_id, Medicine.barcode == payload["barcode"], Medicine.is_deleted == False)):  # noqa
        raise HTTPException(400, "Another medicine already has this barcode")
    m = Medicine(id=uid(), shop_id=ctx.shop_id, **payload)
    db.add(m)
    audit(db, ctx.user, ctx.shop_id, "MEDICINE_CREATE", "medicine", m.id, {"name": m.name})
    db.commit()
    return medicine_card(db, ctx.shop, m)


@router.put("/{medicine_id}")
def update_medicine(medicine_id: str, data: MedicineIn, ctx: Ctx = Depends(require(P_MEDICINES)),
                    db: Session = Depends(get_db)):
    m = db.get(Medicine, medicine_id)
    if not m or m.shop_id != ctx.shop_id:
        raise HTTPException(404, "Medicine not found")
    payload = data.model_dump(exclude_unset=True)
    _clean(payload)
    if payload.get("barcode") and payload["barcode"] != m.barcode and db.scalar(select(Medicine).where(
            Medicine.shop_id == ctx.shop_id, Medicine.barcode == payload["barcode"], Medicine.is_deleted == False)):  # noqa
        raise HTTPException(400, "Another medicine already has this barcode")
    for k, v in payload.items():
        setattr(m, k, v)
    audit(db, ctx.user, ctx.shop_id, "MEDICINE_UPDATE", "medicine", m.id, payload)
    db.commit()
    return medicine_card(db, ctx.shop, m)


@router.delete("/{medicine_id}")
def delete_medicine(medicine_id: str, ctx: Ctx = Depends(require(P_MEDICINES)), db: Session = Depends(get_db)):
    m = db.get(Medicine, medicine_id)
    if not m or m.shop_id != ctx.shop_id:
        raise HTTPException(404, "Medicine not found")
    stock = db.scalar(select(func.coalesce(func.sum(Batch.qty_units), 0)).where(Batch.medicine_id == m.id)) or 0
    if stock > 0:
        raise HTTPException(400, "Medicine has stock. Make it inactive instead of deleting.")
    m.is_deleted = True
    audit(db, ctx.user, ctx.shop_id, "MEDICINE_DELETE", "medicine", m.id, {"name": m.name})
    db.commit()
    return {"ok": True}
