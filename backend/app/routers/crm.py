"""Customers: loyalty points, refill reminders, online orders (public order page) and the public bill link."""
import base64
import time
from collections import defaultdict
from datetime import timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import Ctx, require
from ..models import Customer, LoyaltyTxn, OnlineOrder, Prescription, Sale, SaleItem, Shop, uid
from ..security import P_CUSTOMERS, P_ORDERS
from ..utils import IST, audit, device_code, ist_day_bounds_utc, ist_today, money, next_number, to_dict

router = APIRouter(prefix="/api", tags=["customers"])


def _ist_date(dt):
    return dt.replace(tzinfo=timezone.utc).astimezone(IST).date()


# ----------------------------------------------------------------- customer lookup at the counter
@router.get("/customers/by-phone/{phone}")
def by_phone(phone: str, ctx: Ctx = Depends(require("billing")), db: Session = Depends(get_db)):
    c = db.scalar(select(Customer).where(Customer.shop_id == ctx.shop_id, Customer.phone == phone,
                                         Customer.is_deleted == False))  # noqa: E712
    if not c:
        return None
    last = db.scalars(select(Sale).where(Sale.shop_id == ctx.shop_id, Sale.customer_id == c.id)
                      .order_by(Sale.bill_date.desc()).limit(5)).all()
    shop = ctx.shop
    pts = c.loyalty_points or 0
    return {**to_dict(c), "last_bills": [{"id": s.id, "bill_no": s.bill_no, "date": s.bill_date.isoformat(),
                                          "amount": s.net_amount} for s in last],
            "loyalty": {"enabled": bool(shop.loyalty_enabled), "points": pts,
                        "value": money(pts * (shop.loyalty_point_value or 1)),
                        "min_redeem": shop.loyalty_min_redeem or 0}}


@router.get("/customers/{customer_id}/loyalty")
def loyalty_ledger(customer_id: str, ctx: Ctx = Depends(require(P_CUSTOMERS)), db: Session = Depends(get_db)):
    c = db.get(Customer, customer_id)
    if not c or c.shop_id != ctx.shop_id:
        raise HTTPException(404, "Customer not found")
    rows = db.scalars(select(LoyaltyTxn).where(LoyaltyTxn.customer_id == c.id).order_by(LoyaltyTxn.created_at.desc())).all()
    return {"points": c.loyalty_points or 0, "rows": [to_dict(r) for r in rows]}


class PointsAdjustIn(BaseModel):
    points: float
    reason: Optional[str] = "ADJUST"


@router.post("/customers/{customer_id}/loyalty")
def adjust_points(customer_id: str, data: PointsAdjustIn, ctx: Ctx = Depends(require("settings", "loyalty")),
                  db: Session = Depends(get_db)):
    c = db.get(Customer, customer_id)
    if not c or c.shop_id != ctx.shop_id:
        raise HTTPException(404, "Customer not found")
    c.loyalty_points = round((c.loyalty_points or 0) + data.points, 2)
    db.add(LoyaltyTxn(shop_id=ctx.shop_id, customer_id=c.id, points=data.points, reason="ADJUST"))
    audit(db, ctx.user, ctx.shop_id, "LOYALTY_ADJUST", "customer", c.id, {"points": data.points})
    db.commit()
    return {"points": c.loyalty_points}


@router.get("/loyalty/top")
def loyalty_top(ctx: Ctx = Depends(require(P_CUSTOMERS, "loyalty")), db: Session = Depends(get_db)):
    rows = db.scalars(select(Customer).where(Customer.shop_id == ctx.shop_id, Customer.loyalty_points > 0)
                      .order_by(Customer.loyalty_points.desc()).limit(200)).all()
    return [to_dict(c) for c in rows]


# ----------------------------------------------------------------- refill reminders
@router.get("/refills")
def refill_reminders(days_ahead: int = 7, ctx: Ctx = Depends(require(P_CUSTOMERS, "refill_reminders")),
                     db: Session = Depends(get_db)):
    """Customers whose chronic medicine will finish soon (from 'days supply' entered at billing)."""
    today = ist_today()
    since = today - timedelta(days=400)
    rows = db.execute(
        select(SaleItem, Sale).join(Sale, Sale.id == SaleItem.sale_id)
        .where(Sale.shop_id == ctx.shop_id, SaleItem.refill_days.isnot(None), Sale.customer_phone.isnot(None),
               Sale.status != "CANCELLED", Sale.bill_date >= ist_day_bounds_utc(since)[0])
        .order_by(Sale.bill_date.desc())).all()
    latest = {}
    for it, s in rows:  # keep only the latest purchase per customer + medicine
        key = (s.customer_phone, it.medicine_id)
        if key not in latest:
            latest[key] = (it, s)
    out = []
    for (phone, _), (it, s) in latest.items():
        due = _ist_date(s.bill_date) + timedelta(days=it.refill_days)
        left = (due - today).days
        if left > days_ahead or left < -30:
            continue
        out.append({"customer_name": s.customer_name, "customer_phone": phone, "medicine_id": it.medicine_id,
                    "medicine_name": it.medicine_name, "last_bill_no": s.bill_no,
                    "last_date": _ist_date(s.bill_date).isoformat(), "refill_days": it.refill_days,
                    "due_date": due.isoformat(), "days_left": left})
    return sorted(out, key=lambda r: r["days_left"])


# ----------------------------------------------------------------- online orders (shop side)
@router.get("/orders")
def list_orders(status: Optional[str] = None, ctx: Ctx = Depends(require(P_ORDERS, "online_orders")),
                db: Session = Depends(get_db)):
    stmt = select(OnlineOrder).where(OnlineOrder.shop_id == ctx.shop_id, OnlineOrder.is_deleted == False)  # noqa: E712
    if status:
        stmt = stmt.where(OnlineOrder.status == status)
    return [to_dict(o) for o in db.scalars(stmt.order_by(OnlineOrder.created_at.desc()).limit(300)).all()]


class OrderUpdateIn(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None


@router.put("/orders/{order_id}")
def update_order(order_id: str, data: OrderUpdateIn, ctx: Ctx = Depends(require(P_ORDERS, "online_orders")),
                 db: Session = Depends(get_db)):
    o = db.get(OnlineOrder, order_id)
    if not o or o.shop_id != ctx.shop_id:
        raise HTTPException(404, "Order not found")
    if data.status:
        if data.status not in ("NEW", "ACCEPTED", "READY", "DELIVERED", "CANCELLED"):
            raise HTTPException(400, "Invalid status")
        o.status = data.status
    if data.notes is not None:
        o.notes = data.notes
    audit(db, ctx.user, ctx.shop_id, "ORDER_UPDATE", "order", o.id, data.model_dump(exclude_unset=True))
    db.commit()
    return to_dict(o)


# ----------------------------------------------------------------- public (no login)
_hits = defaultdict(list)


def _rate_limit(request: Request, limit=10, window=600):
    ip = request.client.host if request.client else "?"
    now = time.time()
    _hits[ip] = [t for t in _hits[ip] if now - t < window]
    if len(_hits[ip]) >= limit:
        raise HTTPException(429, "Too many requests. Please try again later.")
    _hits[ip].append(now)


def _public_shop(db, code) -> Shop:
    shop = db.scalar(select(Shop).where(Shop.code == code.upper(), Shop.is_deleted == False))  # noqa: E712
    if not shop or not shop.is_active:
        raise HTTPException(404, "Shop not found")
    return shop


@router.get("/public/shop/{code}")
def public_shop(code: str, db: Session = Depends(get_db)):
    s = _public_shop(db, code)
    from ..security import plan_has
    return {"name": s.name, "code": s.code, "address": s.address, "city": s.city, "phone": s.phone,
            "logo_data": s.logo_data, "orders_enabled": bool(s.online_orders_enabled and plan_has(s, "online_orders"))}


@router.post("/public/shop/{code}/orders")
async def public_order(code: str, request: Request, customer_name: str = Form(...), customer_phone: str = Form(...),
                       items_text: str = Form(""), address: Optional[str] = Form(None),
                       delivery_type: str = Form("PICKUP"), file: Optional[UploadFile] = File(None),
                       db: Session = Depends(get_db)):
    _rate_limit(request)
    shop = _public_shop(db, code)
    from ..security import plan_has
    if not (shop.online_orders_enabled and plan_has(shop, "online_orders")):
        raise HTTPException(400, "This shop is not taking online orders right now")
    phone = "".join(ch for ch in customer_phone if ch.isdigit())[-10:]
    if len(phone) != 10 or not customer_name.strip():
        raise HTTPException(400, "Enter your name and 10-digit mobile number")
    if not items_text.strip() and not file:
        raise HTTPException(400, "Type the medicines you need or upload the prescription")
    rx_id = None
    if file is not None and file.filename:
        raw = await file.read()
        if len(raw) > settings.MAX_RX_FILE_MB * 1024 * 1024:
            raise HTTPException(400, f"File too large. Max {settings.MAX_RX_FILE_MB} MB")
        if file.content_type not in ("image/jpeg", "image/png", "image/webp", "application/pdf"):
            raise HTTPException(400, "Upload a photo or PDF of the prescription")
        rx = Prescription(id=uid(), shop_id=shop.id, patient_name=customer_name.strip(), patient_phone=phone,
                          file_name=file.filename, mime_type=file.content_type,
                          file_data=base64.b64encode(raw).decode(), notes="Online order")
        db.add(rx)
        rx_id = rx.id
    o = OnlineOrder(id=uid(), shop_id=shop.id, customer_name=customer_name.strip()[:150], customer_phone=phone,
                    address=(address or "")[:400], delivery_type="DELIVERY" if delivery_type == "DELIVERY" else "PICKUP",
                    items_text=items_text[:4000], prescription_id=rx_id)
    o.order_no = next_number(db, shop.id, device_code(db), "ORD", "ORD", OnlineOrder, "order_no")
    db.add(o)
    db.commit()
    return {"ok": True, "order_no": o.order_no, "shop_phone": shop.phone,
            "message": f"Order {o.order_no} received. {shop.name} will call / WhatsApp you shortly."}


@router.get("/public/bill/{token}")
def public_bill(token: str, request: Request, db: Session = Depends(get_db)):
    _rate_limit(request, limit=60, window=600)
    if not token or len(token) < 10:
        raise HTTPException(404, "Bill not found")
    sale = db.scalar(select(Sale).where(Sale.public_token == token))
    if not sale:
        raise HTTPException(404, "Bill not found")
    shop = db.get(Shop, sale.shop_id)
    items = db.scalars(select(SaleItem).where(SaleItem.sale_id == sale.id).order_by(SaleItem.created_at)).all()
    hide = {"purchase_rate", "user_id", "shop_id", "public_token", "customer_address", "customer_id",
            "prescription_id", "sync_pending", "server_updated_at"}
    return {"sale": {**{k: v for k, v in to_dict(sale).items() if k not in hide},
                     "items": [{k: v for k, v in to_dict(i).items() if k not in hide} for i in items]},
            "shop": {k: v for k, v in to_dict(shop).items()
                     if k in ("name", "address", "city", "pincode", "phone", "gstin", "drug_license_20",
                              "drug_license_21", "fssai_no", "pharmacist_name", "pharmacist_reg_no", "bill_footer",
                              "logo_data", "upi_id", "state")}}
