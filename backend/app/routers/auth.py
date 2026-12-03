from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import Ctx, get_ctx
from ..models import Shop, User, utcnow
from ..security import (PLAN_FEATURES, ROLE_LABELS, create_token, hash_password, user_permissions, verify_password,
                        validate_password_strength)
from ..deps import allowed_shop_ids
from ..utils import audit, ensure_online_admin, to_dict

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str
    password: str


class ChangePasswordIn(BaseModel):
    old_password: str
    new_password: str


def _profile(user: User, shop, db=None):
    shops = []
    if db is not None and user.shop_id:
        for sid in allowed_shop_ids(user):
            s = db.get(Shop, sid)
            if s and s.is_active and not s.is_deleted:
                shops.append({"id": s.id, "name": s.name, "city": s.city})
    plan = (shop.plan or "PRO").upper() if shop else "PRO"
    return {
        "user": to_dict(user, exclude={"password_hash", "approval_pin", "file_data", "sync_key"}),
        "role_label": ROLE_LABELS.get(user.role, user.role),
        "permissions": sorted(user_permissions(user)),
        "shop": to_dict(shop) if shop else None,
        "shops": shops,
        "plan": plan,
        "features": sorted(PLAN_FEATURES.get(plan, PLAN_FEATURES["PRO"])),
        "mode": settings.APP_MODE,
    }


@router.post("/login")
def login(data: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == data.username.strip().lower(), User.is_deleted == False))  # noqa: E712
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Wrong username or password")
    if not user.is_active:
        raise HTTPException(403, "Your account is disabled. Contact your shop admin.")
    shop = db.get(Shop, user.shop_id) if user.shop_id else None
    if shop is not None and (not shop.is_active or shop.is_deleted):
        raise HTTPException(403, "This shop is disabled. Contact administrator.")
    user.last_login = utcnow()
    audit(db, user, user.shop_id, "LOGIN")
    db.commit()
    return {"token": create_token(user.id, user.role, user.shop_id), **_profile(user, shop, db)}


@router.get("/me")
def me(ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    return _profile(ctx.user, ctx.shop, db)


@router.post("/change-password")
def change_password(data: ChangePasswordIn, ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    ensure_online_admin(db)
    user = db.get(User, ctx.user.id)
    if not verify_password(data.old_password, user.password_hash):
        raise HTTPException(400, "Old password is wrong")
    try:
        validate_password_strength(data.new_password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    user.password_hash = hash_password(data.new_password)
    audit(db, user, user.shop_id, "CHANGE_PASSWORD")
    db.commit()
    return {"ok": True}
