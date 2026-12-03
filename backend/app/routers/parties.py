"""Suppliers, customers and doctors (simple masters)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, require
from ..models import Customer, Doctor, Payment, Sale, Supplier, uid
from ..security import P_BILLING, P_SUPPLIERS
from ..utils import audit, money, to_dict

router = APIRouter(prefix="/api", tags=["parties"])


class PartyIn(BaseModel):
    name: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    gstin: Optional[str] = None
    drug_license: Optional[str] = None
    age: Optional[str] = None
    gender: Optional[str] = None
    notes: Optional[str] = None
    reg_no: Optional[str] = None
    qualification: Optional[str] = None


FIELDS = {
    Supplier: ["name", "contact_person", "phone", "email", "address", "gstin", "drug_license"],
    Customer: ["name", "phone", "address", "age", "gender", "notes"],
    Doctor: ["name", "reg_no", "qualification", "address", "phone"],
}


def _crud(model, path: str, perm: str):
    def list_(q: Optional[str] = None, ctx: Ctx = Depends(require(perm)), db: Session = Depends(get_db)):
        stmt = select(model).where(model.shop_id == ctx.shop_id, model.is_deleted == False)  # noqa: E712
        if q:
            stmt = stmt.where(or_(model.name.ilike(f"%{q}%"), model.phone.ilike(f"%{q}%")))
        return [to_dict(r) for r in db.scalars(stmt.order_by(model.name).limit(200)).all()]

    def create(data: PartyIn, ctx: Ctx = Depends(require(perm)), db: Session = Depends(get_db)):
        payload = {k: v for k, v in data.model_dump(exclude_unset=True).items() if k in FIELDS[model]}
        if not (payload.get("name") or "").strip():
            raise HTTPException(400, "Name is required")
        row = model(id=uid(), shop_id=ctx.shop_id, **payload)
        db.add(row)
        audit(db, ctx.user, ctx.shop_id, f"{path.upper()}_CREATE", path, row.id, payload)
        db.commit()
        return to_dict(row)

    def update(row_id: str, data: PartyIn, ctx: Ctx = Depends(require(perm)), db: Session = Depends(get_db)):
        row = db.get(model, row_id)
        if not row or row.shop_id != ctx.shop_id:
            raise HTTPException(404, "Not found")
        for k, v in data.model_dump(exclude_unset=True).items():
            if k in FIELDS[model]:
                setattr(row, k, v)
        db.commit()
        return to_dict(row)

    def delete(row_id: str, ctx: Ctx = Depends(require(perm)), db: Session = Depends(get_db)):
        row = db.get(model, row_id)
        if not row or row.shop_id != ctx.shop_id:
            raise HTTPException(404, "Not found")
        row.is_deleted = True
        db.commit()
        return {"ok": True}

    router.add_api_route(f"/{path}", list_, methods=["GET"])
    router.add_api_route(f"/{path}", create, methods=["POST"])
    router.add_api_route(f"/{path}/{{row_id}}", update, methods=["PUT"])
    router.add_api_route(f"/{path}/{{row_id}}", delete, methods=["DELETE"])


_crud(Supplier, "suppliers", P_SUPPLIERS)
_crud(Customer, "customers", P_BILLING)
_crud(Doctor, "doctors", P_BILLING)


# ----------------------------------------------------------------- credit (udhaar) ledger
@router.get("/credit/outstanding")
def outstanding(ctx: Ctx = Depends(require(P_BILLING)), db: Session = Depends(get_db)):
    """Customers with unpaid credit bills."""
    rows = db.execute(
        select(Sale.customer_id, Sale.customer_name, Sale.customer_phone,
               func.sum(Sale.net_amount - Sale.paid_amount).label("due"), func.count(Sale.id))
        .where(Sale.shop_id == ctx.shop_id, Sale.status.in_(["COMPLETED", "PARTIAL_RETURN"]),
               Sale.net_amount - Sale.paid_amount > 0.009, Sale.is_deleted == False)  # noqa: E712
        .group_by(Sale.customer_id, Sale.customer_name, Sale.customer_phone)).all()
    return [{"customer_id": r[0], "customer_name": r[1], "customer_phone": r[2], "due": money(r[3]),
             "bills": r[4]} for r in rows]


class CollectIn(BaseModel):
    sale_id: str
    amount: float
    mode: str = "CASH"
    note: Optional[str] = None


@router.post("/credit/collect")
def collect(data: CollectIn, ctx: Ctx = Depends(require(P_BILLING)), db: Session = Depends(get_db)):
    sale = db.get(Sale, data.sale_id)
    if not sale or sale.shop_id != ctx.shop_id:
        raise HTTPException(404, "Bill not found")
    due = money(sale.net_amount - sale.paid_amount)
    if data.amount <= 0 or data.amount > due + 0.01:
        raise HTTPException(400, f"Amount must be between 1 and {due}")
    sale.paid_amount = money(sale.paid_amount + data.amount)
    db.add(Payment(shop_id=ctx.shop_id, customer_id=sale.customer_id, sale_id=sale.id, amount=data.amount,
                   mode=data.mode, note=data.note, user_id=ctx.user.id))
    audit(db, ctx.user, ctx.shop_id, "CREDIT_COLLECT", "sale", sale.id, {"amount": data.amount})
    db.commit()
    return {"ok": True, "due": money(sale.net_amount - sale.paid_amount)}
