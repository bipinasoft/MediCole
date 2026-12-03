from typing import Optional

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from .database import get_db
from .models import Shop, User
from .security import SUPER_ADMIN, decode_token, has_perm, plan_has

bearer = HTTPBearer(auto_error=False)


class Ctx:
    """Request context: who is calling and which shop they are working in."""

    def __init__(self, user: User, shop: Optional[Shop]):
        self.user = user
        self.shop = shop

    @property
    def shop_id(self) -> str:
        if not self.shop:
            raise HTTPException(400, "Please select a shop first")
        return self.shop.id

    @property
    def is_super(self) -> bool:
        return self.user.role == SUPER_ADMIN


def get_ctx(
    creds: HTTPAuthorizationCredentials = Depends(bearer),
    x_shop_id: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> Ctx:
    if not creds:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please login")
    try:
        payload = decode_token(creds.credentials)
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired, please login again")
    user = db.get(User, payload.get("sub"))
    if not user or not user.is_active or user.is_deleted:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User disabled")

    shop = None
    if user.role == SUPER_ADMIN:
        if x_shop_id:  # super admin can open any shop
            shop = db.get(Shop, x_shop_id)
    elif user.shop_id:
        shop_id = user.shop_id
        if x_shop_id and x_shop_id != user.shop_id and x_shop_id in allowed_shop_ids(user):
            shop_id = x_shop_id  # owner with many stores switched shop
        shop = db.get(Shop, shop_id)
        if not shop or not shop.is_active or shop.is_deleted:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This shop is disabled. Contact administrator.")
    return Ctx(user, shop)


def allowed_shop_ids(user) -> list:
    import json
    ids = [user.shop_id] if user.shop_id else []
    try:
        ids += [i for i in json.loads(user.extra_shop_ids or "[]") if i not in ids]
    except Exception:
        pass
    return ids


def require(perm: str, feature: str = None):
    def _dep(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        if not has_perm(ctx.user, perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission for this action")
        if feature and ctx.shop and not plan_has(ctx.shop, feature):
            raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED,
                                "This feature is not in your plan. Ask your administrator to upgrade.")
        return ctx
    return _dep


def can(ctx: Ctx, perm: str) -> bool:
    return has_perm(ctx.user, perm)


def require_super(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    if not ctx.is_super:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only Super Admin can do this")
    return ctx
