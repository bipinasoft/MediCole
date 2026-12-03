"""Passwords, tokens, roles and permissions."""
import base64
import hashlib
import hmac
import os
import secrets
from datetime import timedelta

import jwt

from .config import settings
from .models import utcnow

# ----------------------------------------------------------------- roles
SUPER_ADMIN = "SUPER_ADMIN"
SHOP_ADMIN = "SHOP_ADMIN"  # owner / manager of one shop
PHARMACIST = "PHARMACIST"  # registered pharmacist – billing incl. Rx drugs
CASHIER = "CASHIER"  # billing counter operator
STOCK_KEEPER = "STOCK_KEEPER"  # purchase entry / inventory
ACCOUNTANT = "ACCOUNTANT"  # reports only

ROLES = [SUPER_ADMIN, SHOP_ADMIN, PHARMACIST, CASHIER, STOCK_KEEPER, ACCOUNTANT]

ROLE_LABELS = {
    SUPER_ADMIN: "Super Admin",
    SHOP_ADMIN: "Shop Owner / Admin",
    PHARMACIST: "Pharmacist",
    CASHIER: "Billing Operator",
    STOCK_KEEPER: "Stock Keeper",
    ACCOUNTANT: "Accountant (Reports)",
}

# Permission keys used by API and UI
P_BILLING = "billing"
P_RX_SALE = "rx_sale"  # may sell Schedule H/H1/X items
P_SALE_RETURN = "sale_return"
P_SALE_CANCEL = "sale_cancel"
P_STOCK_VIEW = "stock_view"
P_STOCK_IN = "stock_in"
P_STOCK_ADJUST = "stock_adjust"
P_MEDICINES = "medicines"
P_SUPPLIERS = "suppliers"
P_REPORTS = "reports"
P_USERS = "users"
P_SETTINGS = "settings"
P_SHOPS = "shops"
P_VIEW_PROFIT = "view_profit"  # see purchase rates, margins, profit
P_DISCOUNT = "give_discount"  # may give discounts (up to their limit)
P_APPROVE_DISCOUNT = "approve_discount"  # may approve discounts above limit
P_BILL_DATE = "change_bill_date"  # may back-date a bill
P_ACCOUNTS = "accounts"  # expenses, vouchers, day book
P_GST = "gst"  # GST returns export
P_PURCHASE_ORDER = "purchase_order"
P_ORDERS = "online_orders"
P_CUSTOMERS = "customers"  # loyalty, refill reminders

ALL_PERMISSIONS = {
    P_BILLING: "Billing", P_RX_SALE: "Sell Rx (H/H1/X) medicines", P_DISCOUNT: "Give discount",
    P_APPROVE_DISCOUNT: "Approve higher discounts", P_BILL_DATE: "Change bill date",
    P_SALE_RETURN: "Sales return", P_SALE_CANCEL: "Cancel bill", P_STOCK_VIEW: "View stock",
    P_STOCK_IN: "Purchase / stock in", P_STOCK_ADJUST: "Stock adjust / expiry return",
    P_PURCHASE_ORDER: "Purchase orders", P_MEDICINES: "Medicine master", P_SUPPLIERS: "Suppliers",
    P_CUSTOMERS: "Customers, loyalty, refills", P_ORDERS: "Online orders", P_VIEW_PROFIT: "See profit & purchase rates",
    P_REPORTS: "Reports", P_GST: "GST returns", P_ACCOUNTS: "Expenses & vouchers", P_USERS: "Manage staff",
    P_SETTINGS: "Shop settings",
}

ROLE_PERMISSIONS = {
    SUPER_ADMIN: {"*"},
    SHOP_ADMIN: set(ALL_PERMISSIONS),
    PHARMACIST: {P_BILLING, P_RX_SALE, P_DISCOUNT, P_SALE_RETURN, P_STOCK_VIEW, P_STOCK_IN, P_MEDICINES,
                 P_SUPPLIERS, P_REPORTS, P_CUSTOMERS, P_ORDERS, P_PURCHASE_ORDER},
    CASHIER: {P_BILLING, P_DISCOUNT, P_STOCK_VIEW, P_CUSTOMERS, P_ORDERS},
    STOCK_KEEPER: {P_STOCK_VIEW, P_STOCK_IN, P_STOCK_ADJUST, P_MEDICINES, P_SUPPLIERS, P_PURCHASE_ORDER},
    ACCOUNTANT: {P_STOCK_VIEW, P_REPORTS, P_GST, P_ACCOUNTS, P_VIEW_PROFIT},
}

# Which roles a role may create
CAN_CREATE = {
    SUPER_ADMIN: set(ROLES),
    SHOP_ADMIN: {PHARMACIST, CASHIER, STOCK_KEEPER, ACCOUNTANT},
}


def permissions_for(role: str, custom=None) -> set:
    """custom: JSON text or list from User.custom_permissions (replaces role defaults when set)."""
    if role == SUPER_ADMIN:
        return {"*"}
    if custom:
        import json
        try:
            lst = json.loads(custom) if isinstance(custom, str) else list(custom)
            return {p for p in lst if p in ALL_PERMISSIONS}
        except Exception:
            pass
    return set(ROLE_PERMISSIONS.get(role, set()))


def user_permissions(user) -> set:
    return permissions_for(user.role, getattr(user, "custom_permissions", None))


def has_perm(role_or_user, perm: str) -> bool:
    perms = permissions_for(role_or_user) if isinstance(role_or_user, str) else user_permissions(role_or_user)
    return "*" in perms or perm in perms


# ----------------------------------------------------------------- plans
PLAN_FEATURES = {
    "FREE": {"billing", "stock", "expiry", "basic_reports", "labels", "whatsapp_share"},
    "BASIC": {"billing", "stock", "expiry", "basic_reports", "labels", "whatsapp_share", "gst_reports",
              "purchase_import", "staff_control", "purchase_orders", "accounts", "whatsapp_auto"},
    "PRO": {"billing", "stock", "expiry", "basic_reports", "labels", "whatsapp_share", "gst_reports",
            "purchase_import", "ai_bill_scan", "staff_control", "purchase_orders", "accounts", "whatsapp_auto",
            "loyalty", "refill_reminders", "online_orders", "multi_store"},
}
PLAN_LABELS = {"FREE": "Free", "BASIC": "Basic", "PRO": "Pro"}


def plan_has(shop, feature: str) -> bool:
    if shop is None:
        return True
    return feature in PLAN_FEATURES.get((shop.plan or "PRO").upper(), PLAN_FEATURES["PRO"])


# ----------------------------------------------------------------- passwords (PBKDF2, stdlib only)
_ITER = 240_000


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    return f"pbkdf2_sha256${_ITER}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except Exception:
        return False


def validate_password_strength(password: str):
    if len(password or "") < 6:
        raise ValueError("Password must be at least 6 characters")


# ----------------------------------------------------------------- tokens
def create_token(user_id: str, role: str, shop_id) -> str:
    payload = {"sub": user_id, "role": role, "shop": shop_id,
               "exp": utcnow() + timedelta(hours=settings.TOKEN_HOURS)}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])


def new_sync_key() -> str:
    return secrets.token_urlsafe(32)
