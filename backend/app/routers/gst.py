"""GST data for your CA: GSTR-1, GSTR-3B summary, purchase register (to match with GSTR-2B), HSN and bill-wise.

All supplies are treated as intra-state (CGST + SGST), which is the normal case for a retail chemist.
Each report is available as JSON (for the screen) or as an Excel file (?format=xlsx).
"""
import io
import json
from collections import defaultdict
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, require
from ..models import Purchase, Sale, SaleItem, SaleReturn, Supplier
from ..security import P_GST
from ..utils import IST, ist_day_bounds_utc, ist_today, money

router = APIRouter(prefix="/api/gst", tags=["gst"])
VALID = ("COMPLETED", "PARTIAL_RETURN", "RETURNED")


def _range(date_from, date_to):
    d_to = date_to or ist_today()
    d_from = date_from or d_to.replace(day=1)
    start, _ = ist_day_bounds_utc(d_from)
    _, end = ist_day_bounds_utc(d_to)
    return d_from, d_to, start, end


def _ist(dt):
    from datetime import timezone
    return dt.replace(tzinfo=timezone.utc).astimezone(IST).date()


def _sales(db, shop_id, start, end):
    return db.scalars(select(Sale).where(Sale.shop_id == shop_id, Sale.bill_date >= start, Sale.bill_date < end,
                                         Sale.is_deleted == False).order_by(Sale.bill_date)).all()  # noqa: E712


def _items(db, sale_ids):
    out = defaultdict(list)
    if not sale_ids:
        return out
    for i in range(0, len(sale_ids), 500):
        for it in db.scalars(select(SaleItem).where(SaleItem.sale_id.in_(sale_ids[i:i + 500]))).all():
            out[it.sale_id].append(it)
    return out


def _returns(db, shop_id, start, end):
    """Credit notes in the period, split by GST rate / HSN using the original bill lines."""
    rets = db.scalars(select(SaleReturn).where(SaleReturn.shop_id == shop_id, SaleReturn.created_at >= start,
                                               SaleReturn.created_at < end)).all()
    lines = []
    for r in rets:
        for d in json.loads(r.items_json or "[]"):
            it = db.get(SaleItem, d.get("sale_item_id"))
            if not it or not it.qty_units:
                continue
            f = d["qty_units"] / it.qty_units
            lines.append({"return_no": r.return_no, "date": _ist(r.created_at).isoformat(), "sale_id": r.sale_id,
                          "rate": it.gst_rate or 0, "hsn": it.hsn_code, "qty": d["qty_units"],
                          "taxable": it.taxable_amount * f, "tax": it.tax_amount * f})
    return lines


def _xlsx(sheets: dict, filename: str):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, (headers, rows) in sheets.items():
        ws = wb.create_sheet(name[:31])
        ws.append(headers)
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="DDEFE6")
        for r in rows:
            ws.append(list(r))
        for i, h in enumerate(headers, 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = max(12, min(40, len(str(h)) + 4))
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _out(sheets, fmt, filename, extra=None):
    if fmt == "xlsx":
        return _xlsx(sheets, filename)
    return {**(extra or {}), "sheets": {k: {"headers": h, "rows": [list(r) for r in rows]} for k, (h, rows) in sheets.items()}}


@router.get("/gstr1")
def gstr1(date_from: Optional[date] = None, date_to: Optional[date] = None, format: str = "json",
          ctx: Ctx = Depends(require(P_GST, "gst_reports")), db: Session = Depends(get_db)):
    shop = ctx.shop
    d_from, d_to, start, end = _range(date_from, date_to)
    pos = f"{shop.state_code or (shop.gstin or '')[:2] or ''}-{shop.state or ''}"
    sales = _sales(db, shop.id, start, end)
    items = _items(db, [s.id for s in sales if s.status in VALID])
    b2b, b2cs, hsn = [], defaultdict(lambda: [0.0, 0.0]), defaultdict(lambda: [0, 0.0, 0.0, 0.0])
    for s in sales:
        if s.status not in VALID:
            continue
        by_rate = defaultdict(lambda: [0.0, 0.0])
        for it in items[s.id]:
            by_rate[it.gst_rate or 0][0] += it.taxable_amount
            by_rate[it.gst_rate or 0][1] += it.tax_amount
            h = hsn[(it.hsn_code or "3004", it.gst_rate or 0)]
            h[0] += it.qty_units
            h[1] += it.taxable_amount + it.tax_amount
            h[2] += it.taxable_amount
            h[3] += it.tax_amount
        if s.customer_gstin:
            for rate, (tx, tax) in by_rate.items():
                b2b.append([s.customer_gstin, s.customer_name or "", s.bill_no, _ist(s.bill_date).strftime("%d-%m-%Y"),
                            money(s.net_amount), pos, "N", "Regular B2B", rate, money(tx), money(tax / 2), money(tax / 2)])
        else:
            for rate, (tx, tax) in by_rate.items():
                b2cs[rate][0] += tx
                b2cs[rate][1] += tax
    rets = _returns(db, shop.id, start, end)
    for r in rets:  # B2C returns reduce B2CS of the same rate
        b2cs[r["rate"]][0] -= r["taxable"]
        b2cs[r["rate"]][1] -= r["tax"]
        h = hsn[(r["hsn"] or "3004", r["rate"])]
        h[0] -= r["qty"]
        h[1] -= r["taxable"] + r["tax"]
        h[2] -= r["taxable"]
        h[3] -= r["tax"]
    nos = [s.bill_no for s in sales]
    cancelled = sum(1 for s in sales if s.status == "CANCELLED")
    sheets = {
        "b2b": (["GSTIN of recipient", "Receiver name", "Invoice no", "Invoice date", "Invoice value", "Place of supply",
                 "Reverse charge", "Invoice type", "Rate", "Taxable value", "CGST", "SGST"], b2b),
        "b2cs": (["Type", "Place of supply", "Rate", "Taxable value", "CGST", "SGST"],
                 [["OE", pos, rate, money(v[0]), money(v[1] / 2), money(v[1] / 2)] for rate, v in sorted(b2cs.items())]),
        "hsn": (["HSN", "Description", "UQC", "Total quantity (units)", "Total value", "Rate", "Taxable value",
                 "CGST", "SGST"],
                [[k[0], "Medicaments", "NOS", v[0], money(v[1]), k[1], money(v[2]), money(v[3] / 2), money(v[3] / 2)]
                 for k, v in sorted(hsn.items())]),
        "credit_notes": (["Credit note no", "Date", "Rate", "HSN", "Qty (units)", "Taxable value", "CGST", "SGST"],
                         [[r["return_no"], r["date"], r["rate"], r["hsn"], r["qty"], money(r["taxable"]),
                           money(r["tax"] / 2), money(r["tax"] / 2)] for r in rets]),
        "docs": (["Nature of document", "Sr. no. from", "Sr. no. to", "Total number", "Cancelled"],
                 [["Invoices for outward supply", min(nos) if nos else "", max(nos) if nos else "", len(nos), cancelled]]),
    }
    return _out(sheets, format, f"GSTR1_{shop.code}_{d_from}_{d_to}.xlsx",
                {"from": d_from.isoformat(), "to": d_to.isoformat()})


@router.get("/gstr3b")
def gstr3b(date_from: Optional[date] = None, date_to: Optional[date] = None, format: str = "json",
           ctx: Ctx = Depends(require(P_GST, "gst_reports")), db: Session = Depends(get_db)):
    shop = ctx.shop
    d_from, d_to, start, end = _range(date_from, date_to)
    sales = [s for s in _sales(db, shop.id, start, end) if s.status in VALID]
    items = _items(db, [s.id for s in sales])
    taxable = tax = nil = 0.0
    for s in sales:
        for it in items[s.id]:
            if (it.gst_rate or 0) == 0:
                nil += it.taxable_amount
            else:
                taxable += it.taxable_amount
                tax += it.tax_amount
    for r in _returns(db, shop.id, start, end):
        if r["rate"] == 0:
            nil -= r["taxable"]
        else:
            taxable -= r["taxable"]
            tax -= r["tax"]
    purchases = db.scalars(select(Purchase).where(Purchase.shop_id == shop.id, Purchase.invoice_date >= d_from,
                                                  Purchase.invoice_date <= d_to, Purchase.is_deleted == False)).all()  # noqa
    itc = sum(p.tax_amount or 0 for p in purchases)
    rows = [
        ["3.1(a) Outward taxable supplies", money(taxable), money(tax / 2), money(tax / 2)],
        ["3.1(c) Nil rated / exempted supplies", money(nil), 0, 0],
        ["4(A)(5) ITC – all other (purchases)", "", money(itc / 2), money(itc / 2)],
        ["Net tax payable (approx.)", "", money(max(tax - itc, 0) / 2), money(max(tax - itc, 0) / 2)],
    ]
    sheets = {"gstr3b": (["Section", "Taxable value", "CGST", "SGST"], rows)}
    return _out(sheets, format, f"GSTR3B_{shop.code}_{d_from}_{d_to}.xlsx",
                {"from": d_from.isoformat(), "to": d_to.isoformat(),
                 "note": "ITC shown from purchases entered here. Claim ITC only as per GSTR-2B on the GST portal."})


@router.get("/gstr2b")
def purchase_register(date_from: Optional[date] = None, date_to: Optional[date] = None, format: str = "json",
                      ctx: Ctx = Depends(require(P_GST, "gst_reports")), db: Session = Depends(get_db)):
    """Purchase register – match this with the GSTR-2B downloaded from the GST portal."""
    shop = ctx.shop
    d_from, d_to, _, _ = _range(date_from, date_to)
    purchases = db.scalars(select(Purchase).where(Purchase.shop_id == shop.id, Purchase.invoice_date >= d_from,
                                                  Purchase.invoice_date <= d_to, Purchase.is_deleted == False)  # noqa
                           .order_by(Purchase.invoice_date)).all()
    sups = {s.id: s for s in db.scalars(select(Supplier).where(Supplier.shop_id == shop.id)).all()}
    rows = []
    for p in purchases:
        s = sups.get(p.supplier_id)
        rows.append([s.gstin if s else "", p.supplier_name or (s.name if s else ""), p.invoice_no or "",
                     p.invoice_date.strftime("%d-%m-%Y") if p.invoice_date else "", money(p.taxable_amount),
                     money((p.tax_amount or 0) / 2), money((p.tax_amount or 0) / 2), money(p.total_amount)])
    sheets = {"purchase_register": (["Supplier GSTIN", "Supplier", "Invoice no", "Invoice date", "Taxable value",
                                     "CGST", "SGST", "Invoice value"], rows)}
    return _out(sheets, format, f"Purchase_register_GSTR2B_{shop.code}_{d_from}_{d_to}.xlsx",
                {"from": d_from.isoformat(), "to": d_to.isoformat(),
                 "note": "Compare with GSTR-2B on the GST portal. Missing invoices = ask the supplier to file."})


@router.get("/bill-wise")
def bill_wise(date_from: Optional[date] = None, date_to: Optional[date] = None, format: str = "json",
              ctx: Ctx = Depends(require(P_GST, "gst_reports")), db: Session = Depends(get_db)):
    shop = ctx.shop
    d_from, d_to, start, end = _range(date_from, date_to)
    rows = []
    for s in _sales(db, shop.id, start, end):
        rows.append([_ist(s.bill_date).strftime("%d-%m-%Y"), s.bill_no, s.customer_name or "Cash", s.customer_gstin or "",
                     money(s.taxable_amount), money(s.cgst), money(s.sgst), money(s.net_amount), s.status])
    sheets = {"bill_wise": (["Date", "Bill no", "Customer", "GSTIN", "Taxable", "CGST", "SGST", "Bill amount",
                             "Status"], rows)}
    return _out(sheets, format, f"Tax_bill_wise_{shop.code}_{d_from}_{d_to}.xlsx",
                {"from": d_from.isoformat(), "to": d_to.isoformat()})


@router.get("/date-wise")
def date_wise(date_from: Optional[date] = None, date_to: Optional[date] = None, format: str = "json",
              ctx: Ctx = Depends(require(P_GST, "gst_reports")), db: Session = Depends(get_db)):
    shop = ctx.shop
    d_from, d_to, start, end = _range(date_from, date_to)
    days = defaultdict(lambda: [0, 0.0, 0.0, 0.0])
    for s in _sales(db, shop.id, start, end):
        if s.status not in VALID:
            continue
        d = days[_ist(s.bill_date).isoformat()]
        d[0] += 1
        d[1] += s.taxable_amount
        d[2] += s.cgst + s.sgst
        d[3] += s.net_amount
    rows = [[k, v[0], money(v[1]), money(v[2] / 2), money(v[2] / 2), money(v[3])] for k, v in sorted(days.items())]
    sheets = {"date_wise": (["Date", "Bills", "Taxable", "CGST", "SGST", "Total"], rows)}
    return _out(sheets, format, f"Tax_date_wise_{shop.code}_{d_from}_{d_to}.xlsx",
                {"from": d_from.isoformat(), "to": d_to.isoformat()})
