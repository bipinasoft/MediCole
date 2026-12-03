import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import Date as SADate, DateTime as SADateTime, func, select
from sqlalchemy.orm import Session

from .models import AuditLog, Batch, Counter, StockMovement

IST = timezone(timedelta(hours=5, minutes=30))
HIDDEN_FIELDS = {"password_hash", "file_data", "sync_key", "approval_pin"}


def ist_now() -> datetime:
    return datetime.now(IST)


def ist_today() -> date:
    return ist_now().date()


def ist_day_bounds_utc(d: date):
    """Return naive-UTC start/end datetimes for an IST calendar day."""
    start = datetime(d.year, d.month, d.day, tzinfo=IST).astimezone(timezone.utc).replace(tzinfo=None)
    return start, start + timedelta(days=1)


def financial_year(d: date) -> str:
    """Indian FY code, e.g. 1 Apr 2026 – 31 Mar 2027 -> '2627'."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def money(x) -> float:
    return round(float(x or 0) + 1e-9, 2)


def to_dict(obj, exclude=HIDDEN_FIELDS, extra: dict = None) -> dict:
    out = {}
    for col in obj.__table__.columns:
        if col.name in exclude:
            continue
        v = getattr(obj, col.name)
        if isinstance(v, (datetime, date)):
            v = v.isoformat()
        out[col.name] = v
    if extra:
        out.update(extra)
    return out


def serialize_row(obj) -> dict:
    """Full row (incl. hidden fields) for sync."""
    return to_dict(obj, exclude=set())


def parse_value(col, value):
    if value is None:
        return None
    if isinstance(col.type, SADateTime) and isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", ""))
    if isinstance(col.type, SADate) and isinstance(value, str):
        return date.fromisoformat(value[:10])
    return value


def next_number(db: Session, shop_id: str, device: str, name: str, prefix: str, model=None, field=None) -> str:
    """Generate bill / return numbers: PREFIX-DEVICE-FY-00001.

    The device part (W = web server, D1/D2.. = desktops) makes numbers unique even when
    several counters bill offline at the same time.
    """
    fy = financial_year(ist_today())
    key = f"{shop_id}:{device}:{name}:{fy}"
    counter = db.get(Counter, key)
    stem = f"{prefix}-{device}-{fy}-"
    if counter is None:
        counter = Counter(id=key, value=0)
        # Recover after reinstall: continue from highest existing number
        if model is not None and field is not None:
            col = getattr(model, field)
            last = db.scalar(select(func.max(col)).where(model.shop_id == shop_id, col.like(f"{stem}%")))
            if last:
                try:
                    counter.value = int(last.rsplit("-", 1)[1])
                except ValueError:
                    pass
        db.add(counter)
    counter.value += 1
    db.flush()
    return f"{stem}{counter.value:05d}"


def recompute_batch_qty(db: Session, batch_ids):
    for bid in set(batch_ids):
        total = db.scalar(select(func.coalesce(func.sum(StockMovement.qty_units), 0)).where(
            StockMovement.batch_id == bid, StockMovement.is_deleted == False)) or 0  # noqa: E712
        b = db.get(Batch, bid)
        if b is not None and b.qty_units != int(total):
            b.qty_units = int(total)


def add_movement(db: Session, ctx_user_id, batch: Batch, qty_units: int, mtype: str, ref_id=None, note=None):
    db.add(StockMovement(shop_id=batch.shop_id, batch_id=batch.id, medicine_id=batch.medicine_id,
                         qty_units=int(qty_units), movement_type=mtype, ref_id=ref_id, note=note,
                         user_id=ctx_user_id))
    batch.qty_units = int(batch.qty_units or 0) + int(qty_units)


def audit(db: Session, user, shop_id, action: str, entity: str = None, entity_id: str = None, details=None):
    db.add(AuditLog(shop_id=shop_id, user_id=getattr(user, "id", None), user_name=getattr(user, "full_name", None),
                    action=action, entity=entity, entity_id=entity_id,
                    details=json.dumps(details, default=str) if details is not None else None))


def expiry_status(expiry: date, near_days: int, alert_days: int, today: date = None) -> str:
    today = today or ist_today()
    if expiry is None:
        return "OK"
    if expiry < today:  # labels say "EXP 11/2026" = valid till 30 Nov 2026
        return "EXPIRED"
    left = (expiry - today).days
    if left <= near_days:
        return "CRITICAL"
    if left <= alert_days:
        return "WARNING"
    return "OK"


def split_units(units: int, per_pack: int) -> str:
    per_pack = max(int(per_pack or 1), 1)
    packs, loose = divmod(int(units or 0), per_pack)
    if per_pack == 1:
        return str(units)
    return f"{packs} + {loose}" if loose else f"{packs}"


def get_local(db: Session, key: str, default=None):
    from .models import LocalSetting
    row = db.get(LocalSetting, key)
    return row.value if row else default


def set_local(db: Session, key: str, value):
    from .models import LocalSetting
    row = db.get(LocalSetting, key)
    if row is None:
        db.add(LocalSetting(key=key, value=None if value is None else str(value)))
    else:
        row.value = None if value is None else str(value)


def is_linked_desktop(db: Session) -> bool:
    from .config import settings
    return settings.is_desktop and bool(get_local(db, "shop_id"))


def ensure_online_admin(db: Session):
    """Shop profile and users are master data owned by the central server."""
    from fastapi import HTTPException
    if is_linked_desktop(db):
        raise HTTPException(400, "This change must be done in the web (online) version. "
                                 "It will come to this computer on the next Sync.")


def device_code(db: Session) -> str:
    from .config import settings
    if settings.is_desktop:
        return get_local(db, "device_code", "D0")
    return "W"
