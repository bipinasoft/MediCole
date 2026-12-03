"""Session hook that stamps sync metadata on every insert/update.

* server mode  -> server_updated_at = now (desktops pull by this cursor)
* desktop mode -> sync_pending = True (row will be pushed on next sync)
When the sync engine applies remote rows it sets ``session.info['applying_sync'] = True``
so the incoming timestamps are kept untouched.
"""
from sqlalchemy import event
from sqlalchemy.orm import Session

from .config import settings
from .models import SyncMixin, utcnow


@event.listens_for(Session, "before_flush")
def _stamp_sync_fields(session, flush_context, instances):
    applying = session.info.get("applying_sync", False)
    now = utcnow()
    for obj in list(session.new) + list(session.dirty):
        if not isinstance(obj, SyncMixin):
            continue
        if obj in session.dirty and not session.is_modified(obj, include_collections=False):
            continue
        if settings.is_desktop:
            if not applying:
                obj.updated_at = now
                obj.sync_pending = True
        else:
            if not applying:
                obj.updated_at = now
            obj.server_updated_at = now
            obj.sync_pending = False
