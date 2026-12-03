"""Upload a distributor bill (CSV / Excel / PDF / photo) -> rows matched to your medicines, ready to review."""
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import importers
from ..database import get_db
from ..deps import Ctx, require
from ..models import Medicine, Supplier
from ..security import P_STOCK_IN, P_VIEW_PROFIT, has_perm, plan_has
from .stock import landing_margin, last_purchase_info

router = APIRouter(prefix="/api/purchase-import", tags=["purchase-import"])
MAX_MB = 15


@router.get("/capabilities")
def capabilities(ctx: Ctx = Depends(require(P_STOCK_IN))):
    return {"csv": True, "excel": True, "pdf": True,
            "photo": importers.ai_available() and plan_has(ctx.shop, "ai_bill_scan"),
            "ai": importers.ai_available()}


@router.post("/parse")
async def parse_bill(file: UploadFile = File(...), supplier_id: Optional[str] = Form(None),
                     ctx: Ctx = Depends(require(P_STOCK_IN, "purchase_import")), db: Session = Depends(get_db)):
    raw = await file.read()
    if len(raw) > MAX_MB * 1024 * 1024:
        raise HTTPException(400, f"File too large (max {MAX_MB} MB)")
    is_photo = (file.content_type or "").startswith("image/")
    if is_photo and not plan_has(ctx.shop, "ai_bill_scan"):
        raise HTTPException(402, "Reading bill photos is in the Pro plan. Upload the PDF/CSV instead.")
    try:
        res = importers.read_any(file.filename, file.content_type, raw)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, f"Could not read this file: {e}")

    meds = db.scalars(select(Medicine).where(Medicine.shop_id == ctx.shop_id, Medicine.is_deleted == False)).all()  # noqa
    cands = [(m.id, m.name, m.barcode) for m in meds]
    by_id = {m.id: m for m in meds}
    show_profit = has_perm(ctx.user, P_VIEW_PROFIT)

    # supplier guess from GSTIN or name
    supplier = db.get(Supplier, supplier_id) if supplier_id else None
    hdr = res.get("header") or {}
    if not supplier:
        sups = db.scalars(select(Supplier).where(Supplier.shop_id == ctx.shop_id, Supplier.is_deleted == False)).all()  # noqa
        for g in hdr.get("gstins") or []:
            supplier = next((s for s in sups if s.gstin and s.gstin.upper() == g.upper()), None)
            if supplier:
                break
        if not supplier and hdr.get("supplier_name"):
            hit = importers.best_match(hdr["supplier_name"], None, [(s.id, s.name, None) for s in sups])
            if hit and hit[2] >= 0.8:
                supplier = next(s for s in sups if s.id == hit[0])

    rows = []
    for r in res["rows"]:
        hit = importers.best_match(r["name"], r.get("barcode"), cands)
        med = by_id.get(hit[0]) if hit else None
        upp = med.units_per_pack if med else importers.units_from_pack(r.get("pack"))
        gst = r.get("gst") if r.get("gst") is not None else (med.gst_rate if med else 5)
        margin = landing_margin(r.get("ptr"), r.get("mrp"), gst, r.get("disc"), r.get("qty"), r.get("free"))
        prev = last_purchase_info(db, ctx.shop_id, med.id) if med else None
        row = {**r, "gst": gst, "units_per_pack": upp,
               "match": {"medicine_id": med.id, "name": med.name, "score": hit[2]} if med else None}
        if show_profit:
            row["margin_pct"] = margin
            row["previous_margin_pct"] = prev["margin_pct"] if prev else None
            row["previous_ptr"] = prev["purchase_rate"] if prev else None
        rows.append(row)
    total = sum((r.get("ptr") or 0) * (r.get("qty") or 0) * (1 - (r.get("disc") or 0) / 100) *
                (1 + (r.get("gst") or 0) / 100) for r in rows)
    return {"source": res["source"], "warnings": res.get("warnings", []), "rows": rows,
            "invoice_no": hdr.get("invoice_no"), "invoice_date": hdr.get("invoice_date"),
            "supplier": {"id": supplier.id, "name": supplier.name} if supplier else None,
            "supplier_name_on_bill": hdr.get("supplier_name"), "estimated_total": round(total, 2)}
