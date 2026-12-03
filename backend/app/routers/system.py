"""Desktop-only helpers: safe SQLite backups (automatic daily + on demand from the desktop menu)."""
import logging
import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from ..config import settings

log = logging.getLogger("rn.backup")
router = APIRouter(prefix="/api/system", tags=["system"])


def _db_path() -> Path:
    url = settings.DATABASE_URL
    if not url.startswith("sqlite:///"):
        raise RuntimeError("Backups here are only for the SQLite desktop database")
    return Path(url.replace("sqlite:///", "", 1)).resolve()


def backup_to(target: Path) -> Path:
    """Uses SQLite's online backup API – safe while the app is running (WAL included)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(_db_path()))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


def daily_backup(keep: int = 14):
    folder = _db_path().parent / "backups"
    target = folder / f"rnmedical-{datetime.now():%Y%m%d}.db"
    if not target.exists():
        backup_to(target)
        log.info("Daily backup written to %s", target)
    files = sorted(folder.glob("rnmedical-*.db"))
    for old in files[:-keep]:
        try:
            old.unlink()
        except OSError:
            pass


def start_auto_backup():
    if not settings.is_desktop or not settings.DATABASE_URL.startswith("sqlite"):
        return

    def loop():
        while True:
            try:
                daily_backup()
            except Exception:
                log.exception("auto backup failed")
            time.sleep(6 * 3600)

    threading.Thread(target=loop, daemon=True, name="auto-backup").start()


class BackupIn(BaseModel):
    path: str


@router.post("/backup")
def backup_now(data: BackupIn, request: Request, x_desktop_token: str = Header(None)):
    """Called by the desktop app menu ("Backup data…"). Only from this computer, with the app's token."""
    if not settings.is_desktop:
        raise HTTPException(400, "Desktop only")
    token = os.getenv("RN_DESKTOP_TOKEN")
    if not token or x_desktop_token != token or request.client.host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, "Not allowed")
    out = backup_to(Path(data.path))
    return {"ok": True, "path": str(out)}
