from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, require
from ..models import Shop, User, uid
from ..security import (ALL_PERMISSIONS, CAN_CREATE, P_USERS, ROLE_LABELS, ROLE_PERMISSIONS, ROLES, SUPER_ADMIN,
                        hash_password, user_permissions, validate_password_strength)
import json
from ..utils import audit, ensure_online_admin, to_dict

router = APIRouter(prefix="/api/users", tags=["users"])


class UserIn(BaseModel):
    username: Optional[str] = None
    full_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    password: Optional[str] = None
    is_active: Optional[bool] = None
    shop_id: Optional[str] = None  # super admin only
    custom_permissions: Optional[List[str]] = None  # [] or None = use role defaults
    use_role_defaults: Optional[bool] = None
    max_discount_pct: Optional[float] = None
    extra_shop_ids: Optional[List[str]] = None  # super admin only: more stores for this owner
    approval_pin: Optional[str] = None


@router.get("/roles")
def roles(ctx: Ctx = Depends(require(P_USERS))):
    allowed = CAN_CREATE.get(ctx.user.role, set())
    return {"roles": [{"role": r, "label": ROLE_LABELS[r], "permissions": sorted(ROLE_PERMISSIONS[r]),
                       "can_assign": r in allowed} for r in ROLES],
            "all_permissions": ALL_PERMISSIONS}


@router.get("")
def list_users(shop_id: Optional[str] = None, ctx: Ctx = Depends(require(P_USERS)), db: Session = Depends(get_db)):
    q = select(User).where(User.is_deleted == False)  # noqa: E712
    if ctx.is_super:
        if shop_id:
            q = q.where(User.shop_id == shop_id)
        elif ctx.shop:
            q = q.where(User.shop_id == ctx.shop.id)
    else:
        q = q.where(User.shop_id == ctx.shop_id)
    shops = {s.id: s.name for s in db.scalars(select(Shop)).all()}
    return [to_dict(u, extra={"role_label": ROLE_LABELS.get(u.role, u.role), "shop_name": shops.get(u.shop_id),
                              "effective_permissions": sorted(user_permissions(u)),
                              "has_custom_permissions": bool(u.custom_permissions),
                              "has_pin": bool(u.approval_pin)})
            for u in db.scalars(q.order_by(User.full_name)).all()]


def _apply_extras(ctx: Ctx, user: User, data: "UserIn"):
    if data.use_role_defaults:
        user.custom_permissions = None
    elif data.custom_permissions is not None:
        mine = user_permissions(ctx.user)
        perms = [p for p in data.custom_permissions if p in ALL_PERMISSIONS]
        if "*" not in mine:  # cannot grant what you do not have
            perms = [p for p in perms if p in mine]
        user.custom_permissions = json.dumps(sorted(set(perms)))
    if data.max_discount_pct is not None:
        user.max_discount_pct = max(0.0, min(100.0, data.max_discount_pct))
    if data.extra_shop_ids is not None and ctx.is_super:
        user.extra_shop_ids = json.dumps([i for i in data.extra_shop_ids if i and i != user.shop_id])
    if data.approval_pin:
        if len(data.approval_pin) < 4:
            raise HTTPException(400, "PIN must be at least 4 digits")
        user.approval_pin = hash_password(data.approval_pin)


def _check_role_allowed(ctx: Ctx, role: str):
    if role not in ROLES:
        raise HTTPException(400, "Unknown role")
    if role not in CAN_CREATE.get(ctx.user.role, set()):
        raise HTTPException(403, f"You cannot assign role {ROLE_LABELS.get(role, role)}")


@router.post("")
def create_user(data: UserIn, ctx: Ctx = Depends(require(P_USERS)), db: Session = Depends(get_db)):
    ensure_online_admin(db)
    if not data.username or not data.full_name or not data.role:
        raise HTTPException(400, "Username, full name and role are required")
    _check_role_allowed(ctx, data.role)
    username = data.username.strip().lower()
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(400, "Username already taken")
    try:
        validate_password_strength(data.password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if data.role == SUPER_ADMIN:
        shop_id = None
    elif ctx.is_super:
        shop_id = data.shop_id or (ctx.shop.id if ctx.shop else None)
        if not shop_id or not db.get(Shop, shop_id):
            raise HTTPException(400, "Select the shop for this user")
    else:
        shop_id = ctx.shop_id
    user = User(id=uid(), username=username, full_name=data.full_name, phone=data.phone, email=data.email,
                role=data.role, shop_id=shop_id, password_hash=hash_password(data.password))
    _apply_extras(ctx, user, data)
    db.add(user)
    audit(db, ctx.user, shop_id, "USER_CREATE", "user", user.id, {"username": username, "role": data.role})
    db.commit()
    return to_dict(user)


@router.put("/{user_id}")
def update_user(user_id: str, data: UserIn, ctx: Ctx = Depends(require(P_USERS)), db: Session = Depends(get_db)):
    ensure_online_admin(db)
    user = db.get(User, user_id)
    if not user or user.is_deleted:
        raise HTTPException(404, "User not found")
    is_self = user.id == ctx.user.id
    if is_self and not ctx.is_super:
        # anyone may update their own name, phone and approval PIN – never their own role or permissions
        current_perms = sorted(json.loads(user.custom_permissions)) if user.custom_permissions else None
        changes_role = bool(data.role and data.role != user.role)
        changes_perms = (data.custom_permissions is not None and sorted(set(data.custom_permissions)) != (current_perms or sorted(user_permissions(user)))) \
            or (data.use_role_defaults and current_perms is not None)
        changes_limit = data.max_discount_pct is not None and data.max_discount_pct != user.max_discount_pct
        if changes_role or changes_perms or changes_limit or data.extra_shop_ids is not None or data.is_active is False:
            raise HTTPException(403, "You cannot change your own role or permissions")
        # nothing to change there – make sure the no-op values are not applied below
        data.custom_permissions = None
        data.use_role_defaults = None
        data.max_discount_pct = None
    elif not ctx.is_super:
        if user.shop_id != ctx.shop_id or user.role not in CAN_CREATE.get(ctx.user.role, set()):
            raise HTTPException(403, "You cannot edit this user")
    if data.role and data.role != user.role:
        _check_role_allowed(ctx, data.role)
        user.role = data.role
    for f in ("full_name", "phone", "email", "is_active"):
        v = getattr(data, f)
        if v is not None:
            setattr(user, f, v)
    if data.password:
        try:
            validate_password_strength(data.password)
        except ValueError as e:
            raise HTTPException(400, str(e))
        user.password_hash = hash_password(data.password)
    if ctx.is_super and data.shop_id and user.role != SUPER_ADMIN:
        user.shop_id = data.shop_id
    _apply_extras(ctx, user, data)
    if user.id == ctx.user.id and data.is_active is False:
        raise HTTPException(400, "You cannot disable yourself")
    audit(db, ctx.user, user.shop_id, "USER_UPDATE", "user", user.id,
          {k: v for k, v in data.model_dump(exclude_unset=True).items() if k not in ("password", "approval_pin")})
    db.commit()
    return to_dict(user)
