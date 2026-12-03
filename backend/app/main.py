import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from . import hooks  # noqa: F401  (registers sync stamping)
from .config import settings
from .database import Base, SessionLocal, engine
from .migrate import migrate_columns
from .models import User
from .routers import (accounts, auth, billing, catalog, crm, gst, medicines, notify, parties, purchase_import,
                      reports, shops, stock, sync, system, users)
from .security import SUPER_ADMIN, hash_password

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("rn")

app = FastAPI(title="MediCole", version="1.0.0",
              description="MediCole by Coledra Solutions – pharmacy billing, stock & expiry management with offline desktop sync")

app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

for r in (auth, shops, users, catalog, medicines, crm, parties, stock, purchase_import, billing, reports, gst, accounts,
          notify, sync, system):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    return {"ok": True, "mode": settings.APP_MODE}


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong. Please try again."})


def init_db():
    Base.metadata.create_all(bind=engine)
    migrate_columns()
    if settings.is_desktop:
        return  # desktop users come from the server (or standalone setup)
    db = SessionLocal()
    try:
        if not db.scalar(select(func.count(User.id)).where(User.role == SUPER_ADMIN)):
            db.add(User(username=settings.SUPERADMIN_USERNAME.lower(), full_name="Super Admin", role=SUPER_ADMIN,
                        password_hash=hash_password(settings.SUPERADMIN_PASSWORD)))
            db.commit()
            log.warning("Created super admin '%s'. CHANGE THE PASSWORD after first login.", settings.SUPERADMIN_USERNAME)
    finally:
        db.close()


@app.on_event("startup")
def on_startup():
    init_db()
    sync.start_auto_sync()
    system.start_auto_backup()
    notify.start_scheduler()
    log.info("MediCole started in %s mode", settings.APP_MODE)


# ---- serve the built React app (desktop + simple single-server deployments)
dist = Path(settings.FRONTEND_DIST)
if dist.exists() and (dist / "index.html").exists():
    if (dist / "assets").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        f = dist / full_path
        if full_path and f.is_file():
            return FileResponse(f)
        return FileResponse(dist / "index.html")
