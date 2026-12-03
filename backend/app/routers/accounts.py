"""Expenses & vouchers (payment to suppliers, receipts, cash in/out) and the day book."""
from collections import defaultdict
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, require
from ..models import Payment, Purchase, Sale, SaleReturn, Voucher, uid
from ..security import P_ACCOUNTS
from ..utils import audit, device_code, ist_day_bounds_utc, ist_today, money, next_number, to_dict

router = APIRouter(prefix="/api/accounts", tags=["accounts"])

TYPES = {"EXPENSE": "Expense", "PAYMENT": "Payment to supplier", "RECEIPT": "Receipt from customer",
         "CASH_IN": "Cash in (owner / bank)", "CASH_OUT": "Cash out (owner / bank deposit)"}
EXPENSE_CATEGORIES = ["Rent", "Salary", "Electricity", "Internet / Phone", "Transport / Delivery", "Shop maintenance",
                      "Stationery / Printing", "Tea / Refreshment", "Bank charges", "Licence / Fees", "Software",
                      "Advertising", "Other"]


class VoucherIn(BaseModel):
    voucher_date: Optional[date] = None
    voucher_type: str
    category: Optional[str] = None
    party_name: Optional[str] = None
    supplier_id: Optional[str] = None
    customer_id: Optional[str] = None
    amount: float = Field(gt=0)
    gst_amount: float = 0
    mode: str = "CASH"
    reference: Optional[str] = None
    notes: Optional[str] = None


@router.get("/meta")
def meta(ctx: Ctx = Depends(require(P_ACCOUNTS))):
    return {"types": TYPES, "expense_categories": EXPENSE_CATEGORIES, "modes": ["CASH", "UPI", "CARD", "BANK", "CHEQUE"]}


@router.get("/vouchers")
def list_vouchers(date_from: Optional[date] = None, date_to: Optional[date] = None, voucher_type: Optional[str] = None,
                  ctx: Ctx = Depends(require(P_ACCOUNTS, "accounts")), db: Session = Depends(get_db)):
    d_to = date_to or ist_today()
    d_from = date_from or d_to.replace(day=1)
    stmt = select(Voucher).where(Voucher.shop_id == ctx.shop_id, Voucher.is_deleted == False,  # noqa: E712
                                 Voucher.voucher_date >= d_from, Voucher.voucher_date <= d_to)
    if voucher_type:
        stmt = stmt.where(Voucher.voucher_type == voucher_type)
    rows = db.scalars(stmt.order_by(Voucher.voucher_date.desc(), Voucher.created_at.desc())).all()
    by_cat = defaultdict(float)
    for v in rows:
        if v.voucher_type == "EXPENSE":
            by_cat[v.category or "Other"] += v.amount
    return {"rows": [to_dict(v) for v in rows], "expense_by_category": {k: money(v) for k, v in by_cat.items()},
            "totals": {t: money(sum(v.amount for v in rows if v.voucher_type == t)) for t in TYPES}}


@router.post("/vouchers")
def create_voucher(data: VoucherIn, ctx: Ctx = Depends(require(P_ACCOUNTS, "accounts")), db: Session = Depends(get_db)):
    if data.voucher_type not in TYPES:
        raise HTTPException(400, "Invalid voucher type")
    if data.voucher_type == "EXPENSE" and not data.category:
        raise HTTPException(400, "Select expense category")
    v = Voucher(id=uid(), shop_id=ctx.shop_id, user_id=ctx.user.id, **data.model_dump())
    v.voucher_date = data.voucher_date or ist_today()
    v.voucher_no = next_number(db, ctx.shop_id, device_code(db), "VCH", "V", Voucher, "voucher_no")
    db.add(v)
    audit(db, ctx.user, ctx.shop_id, "VOUCHER_CREATE", "voucher", v.id,
          {"type": v.voucher_type, "amount": v.amount, "category": v.category})
    db.commit()
    return to_dict(v)


@router.delete("/vouchers/{vid}")
def delete_voucher(vid: str, ctx: Ctx = Depends(require(P_ACCOUNTS, "accounts")), db: Session = Depends(get_db)):
    v = db.get(Voucher, vid)
    if not v or v.shop_id != ctx.shop_id:
        raise HTTPException(404, "Not found")
    v.is_deleted = True
    audit(db, ctx.user, ctx.shop_id, "VOUCHER_DELETE", "voucher", v.id, {"amount": v.amount, "no": v.voucher_no})
    db.commit()
    return {"ok": True}


@router.get("/day-book")
def day_book(day: Optional[date] = None, ctx: Ctx = Depends(require(P_ACCOUNTS, "accounts")),
             db: Session = Depends(get_db)):
    """Cash book for one day: what came in and went out, by mode."""
    d = day or ist_today()
    start, end = ist_day_bounds_utc(d)
    sid = ctx.shop_id
    sales = db.execute(select(Sale.payment_mode, func.sum(Sale.paid_amount), func.count(Sale.id)).where(
        Sale.shop_id == sid, Sale.bill_date >= start, Sale.bill_date < end,
        Sale.status.in_(["COMPLETED", "PARTIAL_RETURN", "RETURNED"])).group_by(Sale.payment_mode)).all()
    credit_given = db.scalar(select(func.coalesce(func.sum(Sale.net_amount - Sale.paid_amount), 0)).where(
        Sale.shop_id == sid, Sale.bill_date >= start, Sale.bill_date < end,
        Sale.status.in_(["COMPLETED", "PARTIAL_RETURN"]))) or 0
    collections = db.execute(select(Payment.mode, func.sum(Payment.amount)).where(
        Payment.shop_id == sid, Payment.created_at >= start, Payment.created_at < end).group_by(Payment.mode)).all()
    refunds = db.execute(select(SaleReturn.refund_mode, func.sum(SaleReturn.amount)).where(
        SaleReturn.shop_id == sid, SaleReturn.created_at >= start, SaleReturn.created_at < end)
        .group_by(SaleReturn.refund_mode)).all()
    vouchers = db.scalars(select(Voucher).where(Voucher.shop_id == sid, Voucher.voucher_date == d,
                                                Voucher.is_deleted == False)).all()  # noqa: E712
    purchases = db.scalar(select(func.coalesce(func.sum(Purchase.total_amount), 0)).where(
        Purchase.shop_id == sid, Purchase.invoice_date == d, Purchase.is_deleted == False)) or 0  # noqa: E712

    modes = defaultdict(lambda: {"in": 0.0, "out": 0.0})
    for m, amt, _ in sales:
        modes[m or "CASH"]["in"] += amt or 0
    for m, amt in collections:
        modes[m or "CASH"]["in"] += amt or 0
    for m, amt in refunds:
        modes[m or "CASH"]["out"] += amt or 0
    for v in vouchers:
        key = "in" if v.voucher_type in ("RECEIPT", "CASH_IN") else "out"
        modes[v.mode or "CASH"][key] += v.amount
    return {
        "date": d.isoformat(),
        "sales_by_mode": {m or "CASH": {"amount": money(a), "bills": c} for m, a, c in sales},
        "credit_given": money(credit_given),
        "credit_collected": money(sum(a or 0 for _, a in collections)),
        "refunds": money(sum(a or 0 for _, a in refunds)),
        "expenses": money(sum(v.amount for v in vouchers if v.voucher_type == "EXPENSE")),
        "supplier_payments": money(sum(v.amount for v in vouchers if v.voucher_type == "PAYMENT")),
        "purchases_entered": money(purchases),
        "by_mode": {k: {"in": money(v["in"]), "out": money(v["out"]), "net": money(v["in"] - v["out"])}
                    for k, v in modes.items()},
        "vouchers": [to_dict(v) for v in vouchers],
    }
