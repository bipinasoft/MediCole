"""Shop onboarding (Super Admin) and shop settings (Shop Admin)."""
import re
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, require, require_super
from ..models import Sale, Shop, User
from ..security import P_SETTINGS, SHOP_ADMIN, hash_password, new_sync_key, validate_password_strength
from ..utils import audit, ensure_online_admin, ist_day_bounds_utc, ist_today, to_dict

router = APIRouter(prefix="/api/shops", tags=["shops"])


class ShopIn(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    owner_name: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    state_code: Optional[str] = None
    pincode: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    gstin: Optional[str] = None
    drug_license_20: Optional[str] = None
    drug_license_21: Optional[str] = None
    drug_license_x: Optional[str] = None
    fssai_no: Optional[str] = None
    pharmacist_name: Optional[str] = None
    pharmacist_reg_no: Optional[str] = None
    invoice_prefix: Optional[str] = None
    bill_footer: Optional[str] = None
    print_format: Optional[str] = None
    expiry_alert_days: Optional[int] = None
    near_expiry_days: Optional[int] = None
    block_expired_sale: Optional[bool] = None
    rx_upload_required_h: Optional[bool] = None
    rx_upload_required_h1: Optional[bool] = None
    allow_loose_sale: Optional[bool] = None
    is_active: Optional[bool] = None
    subscription_till: Optional[date] = None
    plan: Optional[str] = None
    logo_data: Optional[str] = None
    upi_id: Optional[str] = None
    public_base_url: Optional[str] = None
    bill_lock_hours: Optional[int] = None
    backdate_days: Optional[int] = None
    default_max_discount: Optional[float] = None
    loyalty_enabled: Optional[bool] = None
    loyalty_points_per_100: Optional[float] = None
    loyalty_point_value: Optional[float] = None
    loyalty_min_redeem: Optional[int] = None
    online_orders_enabled: Optional[bool] = None
    wa_owner_phone: Optional[str] = None
    wa_daily_collection: Optional[bool] = None
    wa_daily_shortage: Optional[bool] = None
    wa_monthly_expiry: Optional[bool] = None
    wa_weekly_near_expiry: Optional[bool] = None
    wa_bill_to_customer: Optional[bool] = None
    # first admin user (only on create)
    admin_username: Optional[str] = None
    admin_password: Optional[str] = None
    admin_full_name: Optional[str] = None


SHOP_ADMIN_EDITABLE = {"owner_name", "address", "city", "state", "state_code", "pincode", "phone", "email",
                       "gstin", "drug_license_20", "drug_license_21", "drug_license_x", "fssai_no",
                       "pharmacist_name", "pharmacist_reg_no", "invoice_prefix", "bill_footer", "print_format",
                       "expiry_alert_days", "near_expiry_days", "block_expired_sale", "rx_upload_required_h",
                       "rx_upload_required_h1", "allow_loose_sale", "logo_data", "upi_id", "public_base_url",
                       "bill_lock_hours", "backdate_days", "default_max_discount", "loyalty_enabled",
                       "loyalty_points_per_100", "loyalty_point_value", "loyalty_min_redeem", "online_orders_enabled",
                       "wa_owner_phone", "wa_daily_collection", "wa_daily_shortage", "wa_monthly_expiry",
                       "wa_weekly_near_expiry", "wa_bill_to_customer"}

GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def _validate(data: dict):
    g = (data.get("gstin") or "").strip().upper()
    if g and not GSTIN_RE.match(g):
        raise HTTPException(400, "GSTIN format looks wrong (15 characters, e.g. 27ABCDE1234F1Z5)")
    if g:
        data["gstin"] = g
        data.setdefault("state_code", g[:2])
    if data.get("print_format") and data["print_format"] not in ("thermal", "thermal58", "a4", "a5"):
        raise HTTPException(400, "print_format must be thermal, thermal58, a4 or a5")
    if data.get("plan") and data["plan"].upper() not in ("FREE", "BASIC", "PRO"):
        raise HTTPException(400, "plan must be FREE, BASIC or PRO")
    if data.get("plan"):
        data["plan"] = data["plan"].upper()
    logo = data.get("logo_data")
    if logo:
        if not logo.startswith("data:image/"):
            raise HTTPException(400, "Logo must be an image")
        if len(logo) > 400_000:
            raise HTTPException(400, "Logo image too large. Use an image under 250 KB.")
    if data.get("public_base_url"):
        data["public_base_url"] = data["public_base_url"].rstrip("/")


def _make_code(db: Session, name: str) -> str:
    base = re.sub(r"[^A-Z0-9]", "", name.upper())[:6] or "SHOP"
    code, i = base, 1
    while db.scalar(select(Shop).where(Shop.code == code)):
        i += 1
        code = f"{base}{i}"
    return code


@router.get("")
def list_shops(ctx: Ctx = Depends(require_super), db: Session = Depends(get_db)):
    shops = db.scalars(select(Shop).where(Shop.is_deleted == False).order_by(Shop.name)).all()  # noqa: E712
    start, end = ist_day_bounds_utc(ist_today())
    out = []
    for s in shops:
        users = db.scalar(select(func.count(User.id)).where(User.shop_id == s.id, User.is_deleted == False))  # noqa
        today = db.scalar(select(func.coalesce(func.sum(Sale.net_amount), 0)).where(
            Sale.shop_id == s.id, Sale.bill_date >= start, Sale.bill_date < end, Sale.status != "CANCELLED"))
        out.append(to_dict(s, extra={"user_count": users, "today_sales": round(today or 0, 2)}))
    return out


@router.post("")
def create_shop(data: ShopIn, ctx: Ctx = Depends(require_super), db: Session = Depends(get_db)):
    ensure_online_admin(db)
    payload = data.model_dump(exclude_unset=True)
    if not (payload.get("name") or "").strip():
        raise HTTPException(400, "Shop name is required")
    _validate(payload)
    admin_username = (payload.pop("admin_username", None) or "").strip().lower()
    admin_password = payload.pop("admin_password", None)
    admin_full_name = payload.pop("admin_full_name", None)
    code = (payload.pop("code", None) or "").strip().upper() or _make_code(db, payload["name"])
    if db.scalar(select(Shop).where(Shop.code == code)):
        raise HTTPException(400, f"Shop code {code} already used")
    shop = Shop(code=code, sync_key=new_sync_key(), **payload)
    if not shop.invoice_prefix:
        shop.invoice_prefix = code[:6]
    db.add(shop)
    db.flush()
    if admin_username:
        if db.scalar(select(User).where(User.username == admin_username)):
            raise HTTPException(400, "Admin username already exists")
        try:
            validate_password_strength(admin_password)
        except ValueError as e:
            raise HTTPException(400, str(e))
        db.add(User(shop_id=shop.id, username=admin_username, full_name=admin_full_name or data.owner_name or "Shop Admin",
                    role=SHOP_ADMIN, password_hash=hash_password(admin_password), phone=data.phone))
    audit(db, ctx.user, shop.id, "SHOP_CREATE", "shop", shop.id, {"name": shop.name})
    db.commit()
    return to_dict(shop, exclude={"password_hash", "file_data"})


@router.get("/current")
def current_shop(ctx: Ctx = Depends(require(P_SETTINGS))):
    return to_dict(ctx.shop) if ctx.shop else None


@router.put("/current")
def update_current_shop(data: ShopIn, ctx: Ctx = Depends(require(P_SETTINGS)), db: Session = Depends(get_db)):
    """Shop admin edits own shop details/settings (used on the printed bill)."""
    ensure_online_admin(db)
    shop = db.get(Shop, ctx.shop_id)
    payload = {k: v for k, v in data.model_dump(exclude_unset=True).items() if k in SHOP_ADMIN_EDITABLE}
    _validate(payload)
    for k, v in payload.items():
        setattr(shop, k, v)
    audit(db, ctx.user, shop.id, "SHOP_SETTINGS_UPDATE", "shop", shop.id, payload)
    db.commit()
    return to_dict(shop)


@router.get("/{shop_id}")
def get_shop(shop_id: str, ctx: Ctx = Depends(require_super), db: Session = Depends(get_db)):
    shop = db.get(Shop, shop_id)
    if not shop:
        raise HTTPException(404, "Shop not found")
    return to_dict(shop, exclude={"password_hash", "file_data"})  # includes sync_key for super admin


@router.put("/{shop_id}")
def update_shop(shop_id: str, data: ShopIn, ctx: Ctx = Depends(require_super), db: Session = Depends(get_db)):
    ensure_online_admin(db)
    shop = db.get(Shop, shop_id)
    if not shop:
        raise HTTPException(404, "Shop not found")
    payload = data.model_dump(exclude_unset=True)
    for k in ("admin_username", "admin_password", "admin_full_name", "code"):
        payload.pop(k, None)
    _validate(payload)
    for k, v in payload.items():
        setattr(shop, k, v)
    audit(db, ctx.user, shop.id, "SHOP_UPDATE", "shop", shop.id, payload)
    db.commit()
    return to_dict(shop, exclude={"password_hash", "file_data"})


@router.post("/{shop_id}/regenerate-sync-key")
def regenerate_key(shop_id: str, ctx: Ctx = Depends(require_super), db: Session = Depends(get_db)):
    ensure_online_admin(db)
    shop = db.get(Shop, shop_id)
    if not shop:
        raise HTTPException(404, "Shop not found")
    shop.sync_key = new_sync_key()
    audit(db, ctx.user, shop.id, "SYNC_KEY_REGENERATE", "shop", shop.id)
    db.commit()
    return {"sync_key": shop.sync_key}
