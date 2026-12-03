"""WhatsApp messages.

Two ways, both supported:
1. Share links (always available, no setup): the app opens WhatsApp with the message ready
   (bill to customer, shortage list to supplier, expiry list, day collection). One tap to send.
2. Automatic messages (needs a WhatsApp Business API account). Configure in backend/.env:
     WA_PROVIDER=meta            (Meta WhatsApp Cloud API)    or   WA_PROVIDER=webhook (any Indian BSP / your gateway)
     WA_TOKEN=...                WA_PHONE_NUMBER_ID=...       WA_WEBHOOK_URL=https://...
     WA_TEMPLATE_REPORT=rn_report   (approved UTILITY template: body "{{1}}", optional DOCUMENT header)
     WA_TEMPLATE_BILL=rn_bill       (approved UTILITY template: body {{1}} shop, {{2}} bill no, {{3}} amount, {{4}} link)
     WA_TEMPLATE_LANG=en
   WhatsApp only allows free text inside 24 hours of the customer writing to you; outside that window
   messages must use pre-approved templates – that is why templates are used here.
Scheduled (server, or a standalone desktop that is online):
   day collection every night, shortage list every morning, expiry list on the 1st of the month,
   near-expiry list with party name every Monday – to the shop owner's WhatsApp number.
"""
import io
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal, get_db
from ..deps import Ctx, get_ctx, require
from ..models import Batch, Medicine, NotificationLog, Sale, SaleReturn, Shop, Supplier, Voucher
from ..security import P_REPORTS, P_SETTINGS, plan_has
from ..utils import ist_day_bounds_utc, ist_now, ist_today, money, split_units, to_dict

log = logging.getLogger("rn.notify")
router = APIRouter(prefix="/api/notify", tags=["notify"])
VALID = ("COMPLETED", "PARTIAL_RETURN", "RETURNED")


def inr(x) -> str:
    x = round(float(x or 0))
    s = str(abs(x))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("-" if x < 0 else "") + "₹" + s


def wa_phone(p: Optional[str]) -> Optional[str]:
    digits = "".join(ch for ch in (p or "") if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    return digits if len(digits) >= 11 else None


# ----------------------------------------------------------------- report builders
def collection_report(db: Session, shop: Shop, day: date = None):
    d = day or ist_today()
    start, end = ist_day_bounds_utc(d)
    rows = db.execute(select(Sale.payment_mode, func.count(Sale.id), func.sum(Sale.net_amount), func.sum(Sale.paid_amount))
                      .where(Sale.shop_id == shop.id, Sale.bill_date >= start, Sale.bill_date < end,
                             Sale.status.in_(VALID)).group_by(Sale.payment_mode)).all()
    bills = sum(r[1] for r in rows)
    total = sum(r[2] or 0 for r in rows)
    paid = defaultdict(float)
    for m, _, net, pd in rows:
        paid[m or "CASH"] += pd or 0
    udhaar = total - sum(paid.values())
    returns = db.scalar(select(func.coalesce(func.sum(SaleReturn.amount), 0)).where(
        SaleReturn.shop_id == shop.id, SaleReturn.created_at >= start, SaleReturn.created_at < end)) or 0
    expenses = db.scalar(select(func.coalesce(func.sum(Voucher.amount), 0)).where(
        Voucher.shop_id == shop.id, Voucher.voucher_date == d, Voucher.voucher_type == "EXPENSE",
        Voucher.is_deleted == False)) or 0  # noqa: E712
    text = (f"*{shop.name}* – collection {d:%d-%m-%Y}\n"
            f"Bills: {bills}   Sale: {inr(total)}\n"
            f"Cash: {inr(paid.get('CASH', 0))}   UPI: {inr(paid.get('UPI', 0))}   Card: {inr(paid.get('CARD', 0))}\n"
            f"Udhaar (credit): {inr(udhaar)}\n"
            f"Returns: {inr(returns)}   Expenses: {inr(expenses)}")
    table = (["Mode", "Bills", "Amount", "Received"], [[m or "CASH", c, money(n), money(p)] for m, c, n, p in rows])
    return text, table


def shortage_report(db: Session, shop: Shop, ctx_like=None):
    from .stock import low_stock
    rows = low_stock(_FakeCtx(shop), db)
    lines = [f"• {r['medicine_name']} – stock {r['stock_display'] or 0}, order {r['suggested_order_packs']} {r['pack_label'] or ''}"
             for r in rows[:40]]
    text = f"*{shop.name}* – shortage list {ist_today():%d-%m-%Y} ({len(rows)} items)\n" + ("\n".join(lines) or "No shortage today 👍")
    if len(rows) > 40:
        text += f"\n…and {len(rows) - 40} more (see app)"
    table = (["Medicine", "Company", "In stock", "Reorder level", "Suggested order"],
             [[r["medicine_name"], r["manufacturer"], r["stock_display"], r["reorder_level"], r["suggested_order_packs"]]
              for r in rows])
    return text, table


def expiry_report(db: Session, shop: Shop, days: int = None, title="expiry list"):
    today = ist_today()
    horizon = today + timedelta(days=days if days is not None else (shop.expiry_alert_days or 90))
    stmt = (select(Batch, Medicine).join(Medicine, Medicine.id == Batch.medicine_id)
            .where(Batch.shop_id == shop.id, Batch.qty_units > 0, Batch.is_deleted == False,  # noqa: E712
                   Batch.expiry_date <= horizon).order_by(Batch.supplier_id, Batch.expiry_date))
    sups = {s.id: s.name for s in db.scalars(select(Supplier).where(Supplier.shop_id == shop.id)).all()}
    by_party = defaultdict(list)
    table_rows = []
    for b, m in db.execute(stmt).all():
        party = sups.get(b.supplier_id, "Unknown party")
        upp = max(m.units_per_pack or 1, 1)
        value = b.qty_units / upp * b.mrp
        status = "EXPIRED" if b.expiry_date < today else f"{(b.expiry_date - today).days} days"
        by_party[party].append(f"  – {m.name} B:{b.batch_no} Exp {b.expiry_date:%m/%y} Qty {split_units(b.qty_units, upp)} ({status})")
        table_rows.append([party, m.name, b.batch_no, b.expiry_date.isoformat(), status, split_units(b.qty_units, upp),
                           money(value)])
    lines = []
    for party, items in by_party.items():
        lines.append(f"*{party}* ({len(items)})")
        lines.extend(items[:15])
        if len(items) > 15:
            lines.append(f"  …{len(items) - 15} more")
    text = f"*{shop.name}* – {title} {today:%d-%m-%Y} ({len(table_rows)} batches)\n" + ("\n".join(lines) or "Nothing expiring 👍")
    table = (["Party (supplier)", "Medicine", "Batch", "Expiry", "Status", "Qty", "Value at MRP"], table_rows)
    return text, table


class _FakeCtx:
    """Lets scheduled jobs reuse request-based helpers."""
    def __init__(self, shop):
        self.shop = shop
        self.shop_id = shop.id
        self.user = None


REPORTS = {
    "DAILY_COLLECTION": lambda db, shop: collection_report(db, shop),
    "DAILY_SHORTAGE": lambda db, shop: shortage_report(db, shop),
    "MONTHLY_EXPIRY": lambda db, shop: expiry_report(db, shop, title="monthly expiry list"),
    "NEAR_EXPIRY": lambda db, shop: expiry_report(db, shop, days=shop.near_expiry_days or 30,
                                                  title="near-expiry list (send for expiry return)"),
}


# ----------------------------------------------------------------- providers
def provider() -> str:
    return (os.getenv("WA_PROVIDER") or "none").lower()


def configured() -> bool:
    p = provider()
    if p == "meta":
        return bool(os.getenv("WA_TOKEN") and os.getenv("WA_PHONE_NUMBER_ID"))
    if p == "webhook":
        return bool(os.getenv("WA_WEBHOOK_URL"))
    return False


def _post_json(url, body, headers=None, timeout=30):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:300]}")


def _meta_upload_xlsx(table, filename) -> Optional[str]:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(table[0])
    for r in table[1]:
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    boundary = uuid.uuid4().hex
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"messaging_product\"\r\n\r\nwhatsapp\r\n".encode(),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"type\"\r\n\r\n{mime}\r\n".encode(),
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
         f"Content-Type: {mime}\r\n\r\n").encode() + buf.getvalue() + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    url = f"https://graph.facebook.com/v21.0/{os.getenv('WA_PHONE_NUMBER_ID')}/media"
    req = urllib.request.Request(url, data=b"".join(parts), method="POST",
                                 headers={"Authorization": f"Bearer {os.getenv('WA_TOKEN')}",
                                          "Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode()).get("id")


def send_whatsapp(to: str, text: str, kind: str, shop: Shop, table=None, template_params=None) -> str:
    """Returns a short status detail. Raises on failure."""
    phone = wa_phone(to)
    if not phone:
        raise RuntimeError("No valid WhatsApp number")
    p = provider()
    if p == "webhook":
        _post_json(os.getenv("WA_WEBHOOK_URL"), {"to": phone, "text": text, "kind": kind, "shop": shop.name,
                                                 "shop_code": shop.code, "rows": table[1] if table else None,
                                                 "headers": table[0] if table else None},
                   {"Authorization": f"Bearer {os.getenv('WA_WEBHOOK_TOKEN', '')}"})
        return "sent via webhook"
    if p != "meta":
        raise RuntimeError("WhatsApp API is not configured (WA_PROVIDER)")
    url = f"https://graph.facebook.com/v21.0/{os.getenv('WA_PHONE_NUMBER_ID')}/messages"
    headers = {"Authorization": f"Bearer {os.getenv('WA_TOKEN')}"}
    lang = os.getenv("WA_TEMPLATE_LANG", "en")
    if kind == "BILL" and os.getenv("WA_TEMPLATE_BILL"):
        tpl = {"name": os.getenv("WA_TEMPLATE_BILL"), "language": {"code": lang},
               "components": [{"type": "body", "parameters": [{"type": "text", "text": str(v)[:200]}
                                                               for v in (template_params or [])]}]}
        _post_json(url, {"messaging_product": "whatsapp", "to": phone, "type": "template", "template": tpl}, headers)
        return "sent (bill template)"
    tpl_name = os.getenv("WA_TEMPLATE_REPORT")
    if tpl_name:
        # template params cannot contain new lines -> flatten; full list goes as an Excel attachment
        flat = " | ".join(line.strip("*• ") for line in text.splitlines() if line.strip())[:1000]
        comps = [{"type": "body", "parameters": [{"type": "text", "text": flat}]}]
        if table and os.getenv("WA_TEMPLATE_REPORT_HAS_DOCUMENT", "0") == "1":
            media_id = _meta_upload_xlsx(table, f"{kind.lower()}_{ist_today()}.xlsx")
            comps.insert(0, {"type": "header", "parameters": [
                {"type": "document", "document": {"id": media_id, "filename": f"{kind.lower()}_{ist_today()}.xlsx"}}]})
        _post_json(url, {"messaging_product": "whatsapp", "to": phone, "type": "template",
                         "template": {"name": tpl_name, "language": {"code": lang}, "components": comps}}, headers)
        return "sent (report template)"
    # free text works only inside the 24-hour customer service window
    _post_json(url, {"messaging_product": "whatsapp", "to": phone, "type": "text", "text": {"body": text[:4000]}}, headers)
    return "sent (text – works only if the owner messaged the business number in the last 24 h)"


def _log(db, shop, kind, to, status, detail):
    db.add(NotificationLog(shop_id=shop.id if shop else None, kind=kind, recipient=to, status=status,
                           detail=str(detail)[:2000]))
    db.commit()


def send_report(db: Session, shop: Shop, kind: str, to: Optional[str] = None) -> dict:
    to = to or shop.wa_owner_phone
    text, table = REPORTS[kind](db, shop)
    if not configured():
        _log(db, shop, kind, to, "SKIPPED", "WhatsApp API not configured")
        return {"ok": False, "message": "WhatsApp API is not set up. Use the Share on WhatsApp button instead.",
                "text": text}
    try:
        detail = send_whatsapp(to, text, kind, shop, table)
        _log(db, shop, kind, to, "SENT", detail)
        return {"ok": True, "message": detail, "text": text}
    except Exception as e:
        _log(db, shop, kind, to, "FAILED", e)
        return {"ok": False, "message": f"Sending failed: {e}", "text": text}


def bill_message(shop: Shop, sale: Sale) -> str:
    from .billing import public_bill_url
    url = public_bill_url(shop, sale)
    t = (f"Thank you for shopping at *{shop.name}*.\nBill {sale.bill_no} dated {ist_now():%d-%m-%Y}\n"
         f"Amount: {inr(sale.net_amount)}")
    if (sale.loyalty_earned_points or 0) > 0:
        t += f"\nLoyalty points earned: {sale.loyalty_earned_points:g}"
    if url:
        t += f"\nView / download bill: {url}"
    if shop.phone:
        t += f"\nFor help call {shop.phone}"
    return t


def send_bill_whatsapp(db: Session, shop: Shop, sale: Sale):
    if not configured() or not sale.customer_phone:
        return
    from .billing import public_bill_url
    try:
        detail = send_whatsapp(sale.customer_phone, bill_message(shop, sale), "BILL", shop,
                               template_params=[shop.name, sale.bill_no, f"{sale.net_amount:.2f}",
                                                public_bill_url(shop, sale) or "-"])
        _log(db, shop, "BILL", sale.customer_phone, "SENT", detail)
    except Exception as e:
        _log(db, shop, "BILL", sale.customer_phone, "FAILED", e)


# ----------------------------------------------------------------- scheduler
SCHEDULE = [  # kind, hour, minute, condition(date), shop flag
    ("DAILY_SHORTAGE", 9, 0, lambda d: True, "wa_daily_shortage"),
    ("MONTHLY_EXPIRY", 9, 15, lambda d: d.day == 1, "wa_monthly_expiry"),
    ("NEAR_EXPIRY", 9, 30, lambda d: d.weekday() == 0, "wa_weekly_near_expiry"),
    ("DAILY_COLLECTION", 21, 30, lambda d: True, "wa_daily_collection"),
]


def run_due_jobs():
    if not configured():
        return
    now = ist_now()
    db = SessionLocal()
    try:
        start, end = ist_day_bounds_utc(now.date())
        shops = db.scalars(select(Shop).where(Shop.is_active == True, Shop.is_deleted == False,  # noqa: E712
                                              Shop.wa_owner_phone.isnot(None))).all()
        for shop in shops:
            if not plan_has(shop, "whatsapp_auto"):
                continue
            for kind, h, m, cond, flag in SCHEDULE:
                if not getattr(shop, flag, False) or not cond(now.date()):
                    continue
                if (now.hour, now.minute) < (h, m):
                    continue
                done = db.scalar(select(func.count(NotificationLog.id)).where(
                    NotificationLog.shop_id == shop.id, NotificationLog.kind == kind,
                    NotificationLog.created_at >= start, NotificationLog.created_at < end))
                if done:
                    continue
                res = send_report(db, shop, kind)
                log.info("WhatsApp %s for %s: %s", kind, shop.name, res["message"])
    finally:
        db.close()


def start_scheduler():
    if os.getenv("RN_DISABLE_SCHEDULER") == "1":
        return
    if settings.is_desktop:
        # a linked desktop leaves this to the central server
        db = SessionLocal()
        try:
            from ..utils import get_local
            if get_local(db, "shop_id"):
                return
        finally:
            db.close()

    def loop():
        time.sleep(30)
        while True:
            try:
                run_due_jobs()
            except Exception:
                log.exception("scheduler error")
            time.sleep(60)

    threading.Thread(target=loop, daemon=True, name="wa-scheduler").start()


# ----------------------------------------------------------------- endpoints
@router.get("/status")
def status(ctx: Ctx = Depends(get_ctx)):
    return {"provider": provider(), "configured": configured(),
            "templates": {"report": bool(os.getenv("WA_TEMPLATE_REPORT")), "bill": bool(os.getenv("WA_TEMPLATE_BILL"))},
            "plan_allows_auto": plan_has(ctx.shop, "whatsapp_auto") if ctx.shop else True}


@router.get("/share/{kind}")
def share_text(kind: str, ctx: Ctx = Depends(require(P_REPORTS)), db: Session = Depends(get_db)):
    kind = kind.upper()
    if kind not in REPORTS:
        raise HTTPException(404, "Unknown report")
    text, _ = REPORTS[kind](db, ctx.shop)
    return {"text": text, "owner_phone": wa_phone(ctx.shop.wa_owner_phone)}


class SendIn(BaseModel):
    to: Optional[str] = None


@router.post("/send/{kind}")
def send_now(kind: str, data: SendIn, ctx: Ctx = Depends(require(P_SETTINGS, "whatsapp_auto")),
             db: Session = Depends(get_db)):
    kind = kind.upper()
    if kind not in REPORTS:
        raise HTTPException(404, "Unknown report")
    return send_report(db, ctx.shop, kind, data.to)


@router.get("/logs")
def logs(ctx: Ctx = Depends(require(P_SETTINGS)), db: Session = Depends(get_db)):
    rows = db.scalars(select(NotificationLog).where(NotificationLog.shop_id == ctx.shop_id)
                      .order_by(NotificationLog.created_at.desc()).limit(100)).all()
    return [to_dict(r) for r in rows]
