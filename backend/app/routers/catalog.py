"""Ready medicine list, medicine / opening-stock CSV import and shop barcodes for labels."""
import csv
import io
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import importers
from ..database import get_db
from ..deps import Ctx, require
from ..models import Batch, Counter, Medicine, uid
from ..security import P_MEDICINES, P_STOCK_IN
from ..utils import add_movement, audit, ist_today

router = APIRouter(prefix="/api/catalog", tags=["catalog"])
READY_FILE = Path(__file__).resolve().parent.parent / "data" / "ready_medicines.csv"


def _ready_rows():
    with open(READY_FILE, encoding="utf-8") as f:
        return list(csv.DictReader(f))


@router.get("/ready")
def ready_list(q: Optional[str] = None, ctx: Ctx = Depends(require(P_MEDICINES)), db: Session = Depends(get_db)):
    have = {n.lower() for n in db.scalars(select(Medicine.name).where(Medicine.shop_id == ctx.shop_id,
                                                                     Medicine.is_deleted == False)).all()}  # noqa: E712
    rows = _ready_rows()
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in r["name"].lower() or ql in r["generic_name"].lower()]
    return [{**r, "already_added": r["name"].lower() in have} for r in rows]


class ReadyImportIn(BaseModel):
    names: Optional[List[str]] = None  # None = all


@router.post("/ready/import")
def import_ready(data: ReadyImportIn, ctx: Ctx = Depends(require(P_MEDICINES)), db: Session = Depends(get_db)):
    have = {n.lower() for n in db.scalars(select(Medicine.name).where(Medicine.shop_id == ctx.shop_id,
                                                                     Medicine.is_deleted == False)).all()}  # noqa: E712
    wanted = {n.lower() for n in data.names} if data.names else None
    added = 0
    for r in _ready_rows():
        if r["name"].lower() in have or (wanted is not None and r["name"].lower() not in wanted):
            continue
        db.add(Medicine(shop_id=ctx.shop_id, name=r["name"], generic_name=r["generic_name"], manufacturer=r["manufacturer"],
                        dosage_form=r["dosage_form"], schedule=r["schedule"], pack_label=r["pack_label"],
                        units_per_pack=int(r["units_per_pack"] or 1), gst_rate=float(r["gst_rate"] or 5),
                        hsn_code=r["hsn_code"], is_cold_chain=r.get("is_cold_chain") == "1", reorder_level=0,
                        notes="From ready list – check schedule & GST on the pack"))
        added += 1
    audit(db, ctx.user, ctx.shop_id, "READY_LIST_IMPORT", "medicine", None, {"added": added})
    db.commit()
    return {"added": added}


# ----------------------------------------------------------------- CSV / Excel import of medicines (+ opening stock)
COLS = {
    "name": ["name", "medicine", "medicine name", "item name", "item", "product", "product name", "brand"],
    "generic_name": ["generic", "generic name", "composition", "salt", "content", "molecule"],
    "manufacturer": ["manufacturer", "company", "mfr", "mfg", "brand owner"],
    "dosage_form": ["form", "dosage form", "type", "category"],
    "schedule": ["schedule", "drug schedule", "sch"],
    "gst_rate": ["gst", "gst%", "gst rate", "tax%", "tax"],
    "hsn_code": ["hsn", "hsn code"],
    "barcode": ["barcode", "ean", "gtin"],
    "pack_label": ["pack type", "pack label", "unit type"],
    "pack": ["pack", "packing", "pack size"],
    "units_per_pack": ["units per pack", "units", "conversion", "tabs per strip", "qty per pack"],
    "rack_location": ["rack", "rack location", "shelf", "location", "box"],
    "reorder_level": ["reorder", "reorder level", "min stock", "minimum stock"],
    "batch_no": ["batch", "batch no", "batch number"],
    "expiry": ["expiry", "exp", "expiry date", "exp date"],
    "qty": ["qty", "quantity", "stock", "opening stock", "closing stock", "balance"],
    "mrp": ["mrp"],
    "purchase_rate": ["purchase rate", "ptr", "rate", "cost", "pur rate"],
}
_S = {s: k for k, v in COLS.items() for s in v}


def _table(filename: str, raw: bytes):
    if filename.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        ws = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True).worksheets[0]
        return [[c for c in r] for r in ws.iter_rows(values_only=True)]
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(io.StringIO(text), dialect))


@router.post("/import-medicines")
async def import_medicines(file: UploadFile = File(...), ctx: Ctx = Depends(require(P_MEDICINES)),
                           db: Session = Depends(get_db)):
    """Columns (any order, common names understood): name, composition, company, schedule, GST, HSN, barcode,
    pack, units per pack, rack, reorder level; optional opening stock: batch, expiry, qty (packs), MRP, purchase rate."""
    from ..security import has_perm
    rows = _table(file.filename or "", await file.read())
    hi, mapping = -1, {}
    for i, r in enumerate(rows[:20]):
        m = {}
        for j, c in enumerate(r):
            k = _S.get(str(c or "").strip().lower())
            if k and k not in m:
                m[k] = j
        if "name" in m and len(m) > len(mapping):
            hi, mapping = i, m
    if not mapping:
        raise HTTPException(400, "Could not find a 'Name' column. First row must have column names.")
    can_stock = has_perm(ctx.user, P_STOCK_IN)
    existing = {m.name.lower(): m for m in db.scalars(select(Medicine).where(Medicine.shop_id == ctx.shop_id,
                                                                             Medicine.is_deleted == False)).all()}  # noqa
    created = updated = stocked = 0
    errors = []
    for n, r in enumerate(rows[hi + 1:], start=hi + 2):
        def g(k):
            j = mapping.get(k)
            v = r[j] if j is not None and j < len(r) else None
            return None if v is None or str(v).strip() == "" else v
        name = str(g("name") or "").strip()
        if not name:
            continue
        try:
            med = existing.get(name.lower())
            upp = int(float(g("units_per_pack"))) if g("units_per_pack") else importers.units_from_pack(g("pack"))
            fields = {"generic_name": g("generic_name"), "manufacturer": g("manufacturer"), "dosage_form": g("dosage_form"),
                      "hsn_code": str(g("hsn_code")) if g("hsn_code") else None,
                      "barcode": str(g("barcode")).split(".")[0] if g("barcode") else None,
                      "pack_label": g("pack_label"), "rack_location": g("rack_location")}
            sch = str(g("schedule") or "").upper().replace("SCHEDULE", "").strip()
            if sch in ("OTC", "G", "H", "H1", "X", "NDPS"):
                fields["schedule"] = sch
            if g("gst_rate") is not None:
                fields["gst_rate"] = float(str(g("gst_rate")).replace("%", ""))
            if g("reorder_level") is not None:
                fields["reorder_level"] = int(float(g("reorder_level")))
            fields = {k: v for k, v in fields.items() if v is not None}
            if med is None:
                med = Medicine(id=uid(), shop_id=ctx.shop_id, name=name, units_per_pack=max(upp, 1),
                               **{"gst_rate": 5, "schedule": "OTC", **fields})
                db.add(med)
                existing[name.lower()] = med
                created += 1
            else:
                for k, v in fields.items():
                    setattr(med, k, v)
                updated += 1
            qty = g("qty")
            if qty is not None and float(qty) > 0:
                if not can_stock:
                    raise ValueError("no permission to add stock")
                exp = importers.parse_expiry(g("expiry"))
                mrp = importers._num(g("mrp"))
                if not exp or not mrp:
                    raise ValueError("opening stock needs expiry and MRP")
                bno = str(g("batch_no") or "OPENING").strip().upper()
                b = db.scalar(select(Batch).where(Batch.shop_id == ctx.shop_id, Batch.medicine_id == med.id,
                                                  Batch.batch_no == bno))
                if b is None:
                    from datetime import date
                    b = Batch(id=uid(), shop_id=ctx.shop_id, medicine_id=med.id, batch_no=bno, qty_units=0,
                              expiry_date=date.fromisoformat(exp), mrp=mrp,
                              purchase_rate=importers._num(g("purchase_rate")) or 0, gst_rate=med.gst_rate)
                    db.add(b)
                add_movement(db, ctx.user.id, b, int(round(float(qty) * max(med.units_per_pack or 1, 1))), "OPENING",
                             None, "CSV import")
                stocked += 1
        except Exception as e:
            errors.append(f"Row {n} ({name}): {e}")
    audit(db, ctx.user, ctx.shop_id, "MEDICINE_IMPORT", "medicine", None,
          {"created": created, "updated": updated, "stock_rows": stocked, "errors": len(errors)})
    db.commit()
    return {"created": created, "updated": updated, "stock_rows": stocked, "errors": errors[:50]}


@router.get("/import-template")
def import_template():
    from fastapi.responses import Response
    text = ("Name,Composition,Company,Schedule,GST,HSN,Barcode,Units per pack,Pack type,Rack,Reorder level,"
            "Batch,Expiry,Qty,MRP,Purchase rate\n"
            "Dolo 650,Paracetamol 650mg,Micro Labs,OTC,5,3004,8901234500011,15,Strip,A1,5,DL2401,11/27,10,33,22.10\n")
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="medicine_import_template.csv"'})


# ----------------------------------------------------------------- shop barcodes (EAN-13, in-store prefix 2)
def _ean13(base12: str) -> str:
    s = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(base12))
    return base12 + str((10 - s % 10) % 10)


class AssignIn(BaseModel):
    medicine_ids: List[str]


@router.post("/assign-barcodes")
def assign_barcodes(data: AssignIn, ctx: Ctx = Depends(require(P_MEDICINES)), db: Session = Depends(get_db)):
    """Give medicines without a barcode an in-store EAN-13 (starts with 2) so you can print labels and scan them."""
    key = f"{ctx.shop_id}:BARCODE"
    c = db.get(Counter, key)
    if c is None:
        c = Counter(id=key, value=0)
        db.add(c)
    shop_num = int(ctx.shop.id.replace("-", "")[:6], 16) % 1000
    done = 0
    for mid in data.medicine_ids:
        m = db.get(Medicine, mid)
        if not m or m.shop_id != ctx.shop_id or m.barcode:
            continue
        c.value += 1
        m.barcode = _ean13(f"2{shop_num:03d}{c.value:08d}")
        done += 1
    db.commit()
    return {"assigned": done}


@router.get("/stats")
def stats(ctx: Ctx = Depends(require(P_MEDICINES)), db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(Medicine.id)).where(Medicine.shop_id == ctx.shop_id, Medicine.is_deleted == False))  # noqa
    nobar = db.scalar(select(func.count(Medicine.id)).where(Medicine.shop_id == ctx.shop_id, Medicine.is_deleted == False,  # noqa
                                                            (Medicine.barcode.is_(None)) | (Medicine.barcode == "")))
    return {"medicines": total, "without_barcode": nobar, "today": ist_today().isoformat()}
