"""Offline-first sync between desktop installs (SQLite) and the central server (PostgreSQL).

Server side (APP_MODE=server)
    POST /api/sync/register   desktop links itself to a shop with shop code + sync key
    POST /api/sync/push       desktop uploads rows it created/changed offline
    POST /api/sync/pull       desktop downloads rows changed on the server (keyset cursor per table)

Desktop side (APP_MODE=desktop)
    GET  /api/sync/status     linked? pending rows? last sync? online?
    POST /api/sync/setup      first-time link of this computer to a shop (or standalone mode)
    POST /api/sync/run        push + pull now (also runs automatically every few minutes)

Conflict rules
    * Rows have UUID ids -> no id clashes between devices.
    * Last write wins on ``updated_at`` for master data (medicines, customers...).
    * Stock never conflicts: it is an append-only movement ledger; batch quantities are
      recomputed from the ledger after every push/pull on both sides.
    * Bill numbers contain the device code (W, D1, D2...) so they never clash.
"""
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal, get_db
from ..deps import Ctx, get_ctx
from ..models import (PUSHABLE_TABLES, SYNC_TABLES, Batch, Shop, StockMovement, User, uid, utcnow)
from ..security import SHOP_ADMIN, hash_password, new_sync_key, validate_password_strength
from ..utils import get_local, parse_value, recompute_batch_qty, serialize_row, set_local

log = logging.getLogger("rn.sync")
router = APIRouter(prefix="/api/sync", tags=["sync"])

TABLES = {m.__tablename__: m for m in SYNC_TABLES}
PULL_LIMIT = 2000
PUSH_CHUNK = 500
_sync_lock = threading.Lock()


# =============================================================== shared helpers
def apply_rows(db: Session, model, rows: List[dict], server_shop_id: Optional[str] = None) -> set:
    """Upsert rows with last-write-wins. Returns batch ids whose stock must be recomputed."""
    cols = {c.name: c for c in model.__table__.columns}
    touched = set()
    is_server = server_shop_id is not None
    for r in rows:
        data = {k: parse_value(cols[k], v) for k, v in r.items()
                if k in cols and k not in ("sync_pending", "server_updated_at", "sync_key")}
        if not data.get("id"):
            continue
        if is_server and "shop_id" in cols:
            data["shop_id"] = server_shop_id  # a device can only write into its own shop
        existing = db.get(model, data["id"])
        incoming_ts = data.get("updated_at")
        if existing is not None:
            if is_server and "shop_id" in cols and existing.shop_id != server_shop_id:
                continue
            local_newer = existing.updated_at and incoming_ts and existing.updated_at > incoming_ts
            if local_newer and (is_server or existing.sync_pending):
                continue
            for k, v in data.items():
                setattr(existing, k, v)
            obj = existing
        else:
            obj = model(**data)
            db.add(obj)
        if not is_server:
            obj.sync_pending = False
        if model is StockMovement:
            touched.add(obj.batch_id)
        elif model is Batch:
            touched.add(obj.id)
    db.flush()
    return touched


def _check_device(db: Session, shop_id: Optional[str], key: Optional[str]) -> Shop:
    if settings.is_desktop:
        raise HTTPException(400, "This endpoint runs on the central server only")
    shop = db.get(Shop, shop_id) if shop_id else None
    if not shop or not key or shop.sync_key != key:
        raise HTTPException(401, "Invalid shop / sync key")
    if not shop.is_active or shop.is_deleted:
        raise HTTPException(403, "Shop is disabled")
    return shop


# =============================================================== server endpoints
class RegisterIn(BaseModel):
    shop_code: str
    sync_key: str
    device_name: Optional[str] = None


@router.post("/register")
def register_device(data: RegisterIn, db: Session = Depends(get_db)):
    if settings.is_desktop:
        raise HTTPException(400, "This endpoint runs on the central server only")
    shop = db.scalar(select(Shop).where(Shop.code == data.shop_code.strip().upper()))
    shop = _check_device(db, shop.id if shop else None, data.sync_key.strip())
    shop.device_count = (shop.device_count or 0) + 1
    code = f"D{shop.device_count}"
    from ..utils import audit
    audit(db, None, shop.id, "DEVICE_REGISTER", "shop", shop.id, {"device": code, "name": data.device_name})
    db.commit()
    return {"shop_id": shop.id, "shop_name": shop.name, "device_code": code}


class PushIn(BaseModel):
    device_code: Optional[str] = None
    changes: Dict[str, List[dict]]


@router.post("/push")
def push(data: PushIn, x_shop_id: str = Header(None), x_sync_key: str = Header(None), db: Session = Depends(get_db)):
    shop = _check_device(db, x_shop_id, x_sync_key)
    allowed = {m.__tablename__: m for m in PUSHABLE_TABLES}
    db.info["applying_sync"] = True
    touched, accepted = set(), {}
    try:
        for model in PUSHABLE_TABLES:  # parent tables first
            rows = data.changes.get(model.__tablename__) or []
            if rows and model.__tablename__ in allowed:
                touched |= apply_rows(db, model, rows, server_shop_id=shop.id)
                accepted[model.__tablename__] = len(rows)
        recompute_batch_qty(db, touched)
        db.commit()
    except Exception as e:
        db.rollback()
        log.exception("push failed")
        raise HTTPException(400, f"Sync push failed: {e}")
    finally:
        db.info.pop("applying_sync", None)
    return {"accepted": accepted, "server_time": utcnow().isoformat()}


class PullIn(BaseModel):
    cursors: Dict[str, List[Optional[str]]] = {}  # table -> [iso_ts, last_id]


@router.post("/pull")
def pull(data: PullIn, x_shop_id: str = Header(None), x_sync_key: str = Header(None), db: Session = Depends(get_db)):
    shop = _check_device(db, x_shop_id, x_sync_key)
    changes, cursors, has_more = {}, {}, False
    for model in SYNC_TABLES:
        t = model.__tablename__
        cur = data.cursors.get(t) or [None, None]
        stmt = select(model).where(model.server_updated_at.isnot(None))
        if model is Shop:
            stmt = stmt.where(Shop.id == shop.id)
        elif model is User:
            stmt = stmt.where(User.shop_id == shop.id)
        else:
            stmt = stmt.where(model.shop_id == shop.id)
        if cur[0]:
            ts = datetime.fromisoformat(cur[0])
            stmt = stmt.where(or_(model.server_updated_at > ts,
                                  and_(model.server_updated_at == ts, model.id > (cur[1] or ""))))
        rows = db.scalars(stmt.order_by(model.server_updated_at, model.id).limit(PULL_LIMIT)).all()
        if not rows:
            cursors[t] = cur
            continue
        out = []
        for r in rows:
            d = serialize_row(r)
            d.pop("sync_key", None)
            out.append(d)
        changes[t] = out
        last = rows[-1]
        if len(rows) == PULL_LIMIT:
            has_more = True
            cursors[t] = [last.server_updated_at.isoformat(), last.id]
        else:
            # small overlap window protects against rows committed slightly late
            cursors[t] = [(last.server_updated_at - timedelta(seconds=5)).isoformat(), ""]
    return {"changes": changes, "cursors": cursors, "has_more": has_more, "server_time": utcnow().isoformat()}


# =============================================================== desktop client
def _http(method: str, url: str, body: Optional[dict] = None, headers: Optional[dict] = None, timeout=60):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode()).get("detail")
        except Exception:
            detail = str(e)
        raise RuntimeError(f"Server said: {detail}")
    except urllib.error.URLError as e:
        raise ConnectionError(f"Cannot reach server ({e.reason}). Working offline.")


def _creds(db: Session):
    url = (get_local(db, "central_url") or "").rstrip("/")
    return url, {"X-Shop-Id": get_local(db, "shop_id") or "", "X-Sync-Key": get_local(db, "sync_key") or ""}


def pending_counts(db: Session) -> dict:
    out = {}
    for m in PUSHABLE_TABLES:
        n = db.scalar(select(func.count()).select_from(m).where(m.sync_pending == True))  # noqa: E712
        if n:
            out[m.__tablename__] = n
    return out


def run_sync() -> dict:
    """Push local changes, then pull server changes. Safe to call any time."""
    if not settings.is_desktop:
        raise RuntimeError("Sync runs only on desktop installs")
    if not _sync_lock.acquire(blocking=False):
        return {"ok": False, "message": "Sync already running"}
    db = SessionLocal()
    try:
        url, headers = _creds(db)
        if not url or not get_local(db, "shop_id"):
            return {"ok": False, "message": "This computer is not linked to a server (standalone mode)"}
        pushed = pulled = 0
        # ---------- push
        for model in PUSHABLE_TABLES:
            while True:
                rows = db.scalars(select(model).where(model.sync_pending == True).limit(PUSH_CHUNK)).all()  # noqa
                if not rows:
                    break
                payload = [serialize_row(r) for r in rows]
                _http("POST", f"{url}/api/sync/push",
                      {"device_code": get_local(db, "device_code"), "changes": {model.__tablename__: payload}}, headers)
                for r in payload:  # clear flag only if row unchanged since we read it
                    db.execute(update(model).where(model.id == r["id"],
                                                   model.updated_at == datetime.fromisoformat(r["updated_at"]))
                               .values(sync_pending=False))
                db.commit()
                pushed += len(rows)
                if len(rows) < PUSH_CHUNK:
                    break
        # ---------- pull
        cursors = json.loads(get_local(db, "pull_cursors") or "{}")
        for _ in range(500):
            resp = _http("POST", f"{url}/api/sync/pull", {"cursors": cursors}, headers, timeout=120)
            db.info["applying_sync"] = True
            touched = set()
            for model in SYNC_TABLES:
                rows = resp["changes"].get(model.__tablename__)
                if rows:
                    touched |= apply_rows(db, model, rows)
                    pulled += len(rows)
            recompute_batch_qty(db, touched)
            cursors = resp["cursors"]
            set_local(db, "pull_cursors", json.dumps(cursors))
            db.commit()
            db.info.pop("applying_sync", None)
            if not resp.get("has_more"):
                break
        set_local(db, "last_sync_at", utcnow().isoformat())
        set_local(db, "last_sync_error", "")
        db.commit()
        return {"ok": True, "pushed": pushed, "pulled": pulled, "message": f"Synced. Sent {pushed}, received {pulled}."}
    except Exception as e:
        db.rollback()
        db.info.pop("applying_sync", None)
        set_local(db, "last_sync_error", str(e))
        set_local(db, "last_sync_attempt", utcnow().isoformat())
        db.commit()
        return {"ok": False, "message": str(e)}
    finally:
        db.close()
        _sync_lock.release()


def start_auto_sync():
    if not settings.is_desktop or settings.AUTO_SYNC_MINUTES <= 0:
        return

    def loop():
        time.sleep(15)
        while True:
            try:
                result = run_sync()
                log.info("auto sync: %s", result.get("message"))
            except Exception:
                log.exception("auto sync error")
            time.sleep(settings.AUTO_SYNC_MINUTES * 60)

    threading.Thread(target=loop, daemon=True, name="auto-sync").start()


# =============================================================== desktop endpoints
@router.get("/info")
def info(db: Session = Depends(get_db)):
    """Public: lets the login screen know whether first-time setup is needed."""
    has_users = db.scalar(select(func.count(User.id))) or 0
    return {"mode": settings.APP_MODE, "linked": bool(get_local(db, "shop_id")),
            "needs_setup": settings.is_desktop and has_users == 0,
            "shop_name": get_local(db, "shop_name")}


@router.get("/status")
def status(ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    if not settings.is_desktop:
        return {"mode": "server", "linked": True, "online": True, "pending": {}, "pending_total": 0}
    url, _ = _creds(db)
    online = False
    if url:
        try:
            _http("GET", f"{url}/api/health", timeout=4)
            online = True
        except Exception:
            online = False
    pend = pending_counts(db)
    return {"mode": "desktop", "linked": bool(get_local(db, "shop_id")), "central_url": url,
            "device_code": get_local(db, "device_code"), "shop_name": get_local(db, "shop_name"),
            "online": online, "pending": pend, "pending_total": sum(pend.values()),
            "last_sync_at": get_local(db, "last_sync_at"), "last_sync_error": get_local(db, "last_sync_error")}


@router.post("/run")
def run_now(ctx: Ctx = Depends(get_ctx)):
    if not settings.is_desktop:
        return {"ok": True, "message": "Web version is always in sync"}
    return run_sync()


class SetupIn(BaseModel):
    standalone: bool = False
    # linked mode
    central_url: Optional[str] = None
    shop_code: Optional[str] = None
    sync_key: Optional[str] = None
    device_name: Optional[str] = None
    # standalone mode
    shop_name: Optional[str] = None
    admin_username: Optional[str] = None
    admin_password: Optional[str] = None
    admin_full_name: Optional[str] = None


@router.post("/setup")
def setup(data: SetupIn, db: Session = Depends(get_db)):
    """First run of a desktop install. Allowed only while the local database has no users."""
    if not settings.is_desktop:
        raise HTTPException(400, "Setup is only for desktop installs")
    if (db.scalar(select(func.count(User.id))) or 0) > 0:
        raise HTTPException(400, "This computer is already set up")

    if data.standalone:
        if not (data.shop_name and data.admin_username and data.admin_password):
            raise HTTPException(400, "Shop name, admin username and password are required")
        try:
            validate_password_strength(data.admin_password)
        except ValueError as e:
            raise HTTPException(400, str(e))
        code = "".join(ch for ch in data.shop_name.upper() if ch.isalnum())[:6] or "SHOP"
        shop = Shop(id=uid(), name=data.shop_name, code=code, invoice_prefix=code, sync_key=new_sync_key())
        db.add(shop)
        db.add(User(shop_id=shop.id, username=data.admin_username.strip().lower(),
                    full_name=data.admin_full_name or "Shop Admin", role=SHOP_ADMIN,
                    password_hash=hash_password(data.admin_password)))
        set_local(db, "device_code", "D0")
        set_local(db, "shop_name", shop.name)
        db.commit()
        return {"ok": True, "message": "Standalone shop created. Please login."}

    if not (data.central_url and data.shop_code and data.sync_key):
        raise HTTPException(400, "Server address, shop code and sync key are required")
    url = data.central_url.strip().rstrip("/")
    try:
        reg = _http("POST", f"{url}/api/sync/register",
                    {"shop_code": data.shop_code, "sync_key": data.sync_key.strip(), "device_name": data.device_name})
    except Exception as e:
        raise HTTPException(400, str(e))
    set_local(db, "central_url", url)
    set_local(db, "shop_id", reg["shop_id"])
    set_local(db, "shop_name", reg["shop_name"])
    set_local(db, "sync_key", data.sync_key.strip())
    set_local(db, "device_code", reg["device_code"])
    db.commit()
    result = run_sync()  # download shop profile, users, medicines and stock
    if not result.get("ok"):
        raise HTTPException(400, f"Linked, but first download failed: {result.get('message')}. Try Sync again.")
    return {"ok": True, "device_code": reg["device_code"], "message": result["message"] + " Please login."}
