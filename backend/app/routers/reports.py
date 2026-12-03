"""Dashboard and reports (sales, GST, H1/X registers, stock valuation, top sellers, audit)."""
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, get_ctx, require
from ..models import AuditLog, Batch, Medicine, Purchase, Sale, SaleItem, SaleReturn
from ..security import P_REPORTS, P_STOCK_VIEW, has_perm
from ..utils import IST, ist_day_bounds_utc, ist_today, money, to_dict, split_units

router = APIRouter(prefix="/api/reports", tags=["reports"])

VALID = ("COMPLETED", "PARTIAL_RETURN", "RETURNED")


def _range(date_from: Optional[date], date_to: Optional[date]):
    d_to = date_to or ist_today()
    d_from = date_from or d_to
    start, _ = ist_day_bounds_utc(d_from)
    _, end = ist_day_bounds_utc(d_to)
    return d_from, d_to, start, end


def _ist_date(dt):
    from datetime import timezone
    return dt.replace(tzinfo=timezone.utc).astimezone(IST).date()


@router.get("/dashboard")
def dashboard(ctx: Ctx = Depends(require(P_STOCK_VIEW)), db: Session = Depends(get_db)):
    ctx.shop_id  # raises if no shop selected
    shop = ctx.shop
    today = ist_today()
    start, end = ist_day_bounds_utc(today)
    sales_q = select(func.count(Sale.id), func.coalesce(func.sum(Sale.net_amount), 0)).where(
        Sale.shop_id == shop.id, Sale.bill_date >= start, Sale.bill_date < end, Sale.status.in_(VALID))
    bills, total = db.execute(sales_q).one()
    returns = db.scalar(select(func.coalesce(func.sum(SaleReturn.amount), 0)).where(
        SaleReturn.shop_id == shop.id, SaleReturn.created_at >= start, SaleReturn.created_at < end)) or 0
    by_mode = db.execute(select(Sale.payment_mode, func.sum(Sale.paid_amount)).where(
        Sale.shop_id == shop.id, Sale.bill_date >= start, Sale.bill_date < end, Sale.status.in_(VALID))
        .group_by(Sale.payment_mode)).all()

    base = select(func.count(Batch.id)).where(Batch.shop_id == shop.id, Batch.qty_units > 0, Batch.is_deleted == False)  # noqa
    expired = db.scalar(base.where(Batch.expiry_date < today))
    critical = db.scalar(base.where(Batch.expiry_date >= today,
                                    Batch.expiry_date <= today + timedelta(days=shop.near_expiry_days or 30)))
    warning = db.scalar(base.where(Batch.expiry_date > today + timedelta(days=shop.near_expiry_days or 30),
                                   Batch.expiry_date <= today + timedelta(days=shop.expiry_alert_days or 90)))
    from .stock import low_stock
    low = len(low_stock(ctx, db))

    # last 7 days trend
    trend = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        s, e = ist_day_bounds_utc(d)
        amt = db.scalar(select(func.coalesce(func.sum(Sale.net_amount), 0)).where(
            Sale.shop_id == shop.id, Sale.bill_date >= s, Sale.bill_date < e, Sale.status.in_(VALID))) or 0
        trend.append({"date": d.isoformat(), "amount": money(amt)})

    out = {"today": {"bills": bills, "sales": money(total), "returns": money(returns),
                     "net": money(total - returns), "by_mode": {m or "CASH": money(v) for m, v in by_mode}},
           "expiry": {"expired": expired, "critical": critical, "warning": warning,
                      "near_expiry_days": shop.near_expiry_days, "expiry_alert_days": shop.expiry_alert_days},
           "low_stock": low, "trend": trend}
    if not has_perm(ctx.user, P_REPORTS):
        out["today"].pop("by_mode")
    return out


@router.get("/sales")
def sales_report(date_from: Optional[date] = None, date_to: Optional[date] = None,
                 ctx: Ctx = Depends(require(P_REPORTS)), db: Session = Depends(get_db)):
    d_from, d_to, start, end = _range(date_from, date_to)
    sales = db.scalars(select(Sale).where(Sale.shop_id == ctx.shop_id, Sale.bill_date >= start,
                                          Sale.bill_date < end, Sale.status.in_(VALID))).all()
    rets = db.scalars(select(SaleReturn).where(SaleReturn.shop_id == ctx.shop_id, SaleReturn.created_at >= start,
                                               SaleReturn.created_at < end)).all()
    days = defaultdict(lambda: {"bills": 0, "gross": 0.0, "discount": 0.0, "taxable": 0.0, "gst": 0.0, "net": 0.0,
                                "returns": 0.0, "cash": 0.0, "upi": 0.0, "card": 0.0, "credit_due": 0.0})
    for s in sales:
        d = days[_ist_date(s.bill_date).isoformat()]
        d["bills"] += 1
        d["gross"] += s.gross_amount
        d["discount"] += s.item_discount + s.bill_discount
        d["taxable"] += s.taxable_amount
        d["gst"] += s.cgst + s.sgst + s.igst
        d["net"] += s.net_amount
        key = {"CASH": "cash", "UPI": "upi", "CARD": "card"}.get(s.payment_mode)
        if key:
            d[key] += s.paid_amount
        d["credit_due"] += s.net_amount - s.paid_amount
    for r in rets:
        days[_ist_date(r.created_at).isoformat()]["returns"] += r.amount
    rows = [{"date": k, **{kk: (money(vv) if isinstance(vv, float) else vv) for kk, vv in v.items()}}
            for k, v in sorted(days.items())]
    totals = defaultdict(float)
    for r in rows:
        for k, v in r.items():
            if k != "date":
                totals[k] += v
    return {"from": d_from.isoformat(), "to": d_to.isoformat(), "rows": rows,
            "totals": {k: money(v) for k, v in totals.items()}}


@router.get("/gst")
def gst_report(date_from: Optional[date] = None, date_to: Optional[date] = None,
               ctx: Ctx = Depends(require(P_REPORTS)), db: Session = Depends(get_db)):
    """Rate-wise and HSN-wise outward supply summary (helps GSTR-1 / GSTR-3B)."""
    d_from, d_to, start, end = _range(date_from, date_to)
    rows = db.execute(
        select(SaleItem.gst_rate, SaleItem.hsn_code, func.sum(SaleItem.taxable_amount), func.sum(SaleItem.tax_amount),
               func.sum(SaleItem.qty_units))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(Sale.shop_id == ctx.shop_id, Sale.bill_date >= start, Sale.bill_date < end, Sale.status.in_(VALID))
        .group_by(SaleItem.gst_rate, SaleItem.hsn_code)).all()
    by_rate = defaultdict(lambda: {"taxable": 0.0, "cgst": 0.0, "sgst": 0.0, "total_tax": 0.0})
    hsn = []
    for rate, code, taxable, tax, qty in rows:
        r = by_rate[rate or 0]
        r["taxable"] += taxable or 0
        r["cgst"] += (tax or 0) / 2
        r["sgst"] += (tax or 0) / 2
        r["total_tax"] += tax or 0
        hsn.append({"hsn_code": code, "gst_rate": rate, "qty_units": qty, "taxable": money(taxable),
                    "tax": money(tax)})
    purchase_tax = db.scalar(select(func.coalesce(func.sum(Purchase.tax_amount), 0)).where(
        Purchase.shop_id == ctx.shop_id, Purchase.invoice_date >= d_from, Purchase.invoice_date <= d_to)) or 0
    return {"from": d_from.isoformat(), "to": d_to.isoformat(),
            "by_rate": [{"gst_rate": k, **{kk: money(vv) for kk, vv in v.items()}} for k, v in sorted(by_rate.items())],
            "hsn": hsn, "input_tax_on_purchases": money(purchase_tax)}


def _register(db, shop_id, schedules, start, end):
    rows = db.execute(
        select(Sale, SaleItem).join(SaleItem, SaleItem.sale_id == Sale.id)
        .where(Sale.shop_id == shop_id, Sale.bill_date >= start, Sale.bill_date < end,
               SaleItem.schedule.in_(schedules), Sale.status != "CANCELLED")
        .order_by(Sale.bill_date)).all()
    out = []
    for i, (s, it) in enumerate(rows, 1):
        out.append({"sr_no": i, "date": _ist_date(s.bill_date).isoformat(), "bill_no": s.bill_no,
                    "patient_name": s.customer_name, "patient_phone": s.customer_phone,
                    "patient_address": s.customer_address, "doctor_name": s.doctor_name,
                    "doctor_reg_no": s.doctor_reg_no, "doctor_address": s.doctor_address,
                    "medicine_name": it.medicine_name, "generic_name": it.generic_name, "schedule": it.schedule,
                    "batch_no": it.batch_no, "manufacturer": it.manufacturer,
                    "qty": split_units(it.qty_units, it.units_per_pack), "qty_units": it.qty_units,
                    "returned_units": it.returned_units, "prescription_id": s.prescription_id,
                    "pharmacist": s.pharmacist_name})
    return out


@router.get("/h1-register")
def h1_register(date_from: Optional[date] = None, date_to: Optional[date] = None,
                ctx: Ctx = Depends(require(P_REPORTS)), db: Session = Depends(get_db)):
    """Schedule H1 register – Rule 65(3)(h). Keep for 3 years, show on inspection."""
    d_from, d_to, start, end = _range(date_from, date_to)
    return {"from": d_from.isoformat(), "to": d_to.isoformat(), "rows": _register(db, ctx.shop_id, ["H1"], start, end)}


@router.get("/x-register")
def x_register(date_from: Optional[date] = None, date_to: Optional[date] = None,
               ctx: Ctx = Depends(require(P_REPORTS)), db: Session = Depends(get_db)):
    """Schedule X / NDPS dispensing register (prescription copies retained 2 years)."""
    d_from, d_to, start, end = _range(date_from, date_to)
    return {"from": d_from.isoformat(), "to": d_to.isoformat(),
            "rows": _register(db, ctx.shop_id, ["X", "NDPS"], start, end)}


@router.get("/rx-sales")
def rx_sales(date_from: Optional[date] = None, date_to: Optional[date] = None,
             ctx: Ctx = Depends(require(P_REPORTS)), db: Session = Depends(get_db)):
    """All prescription (H/H1/X/NDPS) sales – useful for inspections."""
    d_from, d_to, start, end = _range(date_from, date_to)
    return {"from": d_from.isoformat(), "to": d_to.isoformat(),
            "rows": _register(db, ctx.shop_id, ["H", "H1", "X", "NDPS"], start, end)}


@router.get("/stock-valuation")
def stock_valuation(ctx: Ctx = Depends(require(P_REPORTS)), db: Session = Depends(get_db)):
    from ..security import P_VIEW_PROFIT
    show_cost = has_perm(ctx.user, P_VIEW_PROFIT)
    rows = db.execute(select(Medicine, Batch).join(Batch, Batch.medicine_id == Medicine.id).where(
        Medicine.shop_id == ctx.shop_id, Batch.qty_units > 0, Batch.is_deleted == False)).all()  # noqa: E712
    agg = {}
    today = ist_today()
    for m, b in rows:
        upp = max(m.units_per_pack or 1, 1)
        a = agg.setdefault(m.id, {"medicine_name": m.name, "manufacturer": m.manufacturer, "schedule": m.schedule,
                                  "units": 0, "units_per_pack": upp, "value_cost": 0.0, "value_mrp": 0.0,
                                  "expired_units": 0})
        a["units"] += b.qty_units
        a["value_cost"] += b.qty_units / upp * (b.purchase_rate or 0)
        a["value_mrp"] += b.qty_units / upp * (b.mrp or 0)
        if b.expiry_date < today:
            a["expired_units"] += b.qty_units
    items = sorted(agg.values(), key=lambda r: r["medicine_name"])
    for a in items:
        a["stock_display"] = split_units(a["units"], a["units_per_pack"])
        a["value_cost"] = money(a["value_cost"])
        a["value_mrp"] = money(a["value_mrp"])
    total_cost = money(sum(a["value_cost"] for a in items))
    if not show_cost:
        for a in items:
            a.pop("value_cost", None)
        total_cost = None
    return {"items": items, "total_cost": total_cost, "total_mrp": money(sum(a["value_mrp"] for a in items))}


@router.get("/top-selling")
def top_selling(date_from: Optional[date] = None, date_to: Optional[date] = None, limit: int = 25,
                ctx: Ctx = Depends(require(P_REPORTS)), db: Session = Depends(get_db)):
    d_from, d_to, start, end = _range(date_from or (ist_today() - timedelta(days=30)), date_to)
    rows = db.execute(
        select(SaleItem.medicine_id, SaleItem.medicine_name, func.sum(SaleItem.qty_units - SaleItem.returned_units),
               func.sum(SaleItem.amount), func.max(SaleItem.units_per_pack))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(Sale.shop_id == ctx.shop_id, Sale.bill_date >= start, Sale.bill_date < end, Sale.status.in_(VALID))
        .group_by(SaleItem.medicine_id, SaleItem.medicine_name)
        .order_by(func.sum(SaleItem.amount).desc()).limit(limit)).all()
    return {"from": d_from.isoformat(), "to": d_to.isoformat(),
            "rows": [{"medicine_id": r[0], "medicine_name": r[1], "qty": split_units(r[2], r[4]), "amount": money(r[3])}
                     for r in rows]}


@router.get("/audit")
def audit_log(limit: int = 500, date_from: Optional[date] = None, date_to: Optional[date] = None,
              user_id: Optional[str] = None, action: Optional[str] = None,
              ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    """Activity report: who did what, and when."""
    from fastapi import HTTPException
    from ..security import P_USERS
    if not has_perm(ctx.user, P_USERS):
        raise HTTPException(403, "Not allowed")
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(min(limit, 5000))
    if ctx.shop:
        stmt = stmt.where(AuditLog.shop_id == ctx.shop.id)
    if date_from or date_to:
        _, _, start, end = _range(date_from, date_to)
        stmt = stmt.where(AuditLog.created_at >= start, AuditLog.created_at < end)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"%{action.upper()}%"))
    return [to_dict(a) for a in db.scalars(stmt).all()]


@router.get("/profit")
def profit_report(date_from: Optional[date] = None, date_to: Optional[date] = None,
                  ctx: Ctx = Depends(require("view_profit")), db: Session = Depends(get_db)):
    """Gross profit = sale value (excl. GST) – purchase cost (excl. GST), item-wise and day-wise."""
    d_from, d_to, start, end = _range(date_from, date_to)
    rows = db.execute(select(Sale, SaleItem).join(SaleItem, SaleItem.sale_id == Sale.id).where(
        Sale.shop_id == ctx.shop_id, Sale.bill_date >= start, Sale.bill_date < end, Sale.status.in_(VALID))).all()
    days = defaultdict(lambda: [0.0, 0.0])
    meds = defaultdict(lambda: [0.0, 0.0, 0])
    for s, it in rows:
        sold_units = it.qty_units - (it.returned_units or 0)
        if it.qty_units <= 0:
            continue
        f = sold_units / it.qty_units
        sale_val = it.taxable_amount * f
        cost = (it.purchase_rate or 0) / max(it.units_per_pack or 1, 1) * sold_units
        d = days[_ist_date(s.bill_date).isoformat()]
        d[0] += sale_val
        d[1] += cost
        m = meds[it.medicine_name]
        m[0] += sale_val
        m[1] += cost
        m[2] += sold_units
    day_rows = [{"date": k, "sale": money(v[0]), "cost": money(v[1]), "profit": money(v[0] - v[1]),
                 "margin_pct": round((v[0] - v[1]) / v[0] * 100, 1) if v[0] else 0} for k, v in sorted(days.items())]
    med_rows = sorted([{"medicine_name": k, "units": v[2], "sale": money(v[0]), "cost": money(v[1]),
                        "profit": money(v[0] - v[1]), "margin_pct": round((v[0] - v[1]) / v[0] * 100, 1) if v[0] else 0}
                       for k, v in meds.items()], key=lambda r: -r["profit"])
    ts, tc = sum(v[0] for v in days.values()), sum(v[1] for v in days.values())
    return {"from": d_from.isoformat(), "to": d_to.isoformat(), "rows": day_rows, "items": med_rows[:200],
            "totals": {"sale": money(ts), "cost": money(tc), "profit": money(ts - tc),
                       "margin_pct": round((ts - tc) / ts * 100, 1) if ts else 0},
            "note": "Sale value and cost both exclude GST. Items with no purchase rate count as zero cost."}
