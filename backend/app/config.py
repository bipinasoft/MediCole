"""Application settings. Reads a simple .env file (no extra dependency) and environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_file():
    env_path = Path(os.getenv("RN_ENV_FILE", BASE_DIR / ".env"))
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #")[0].strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


_load_env_file()


class Settings:
    APP_MODE: str = os.getenv("APP_MODE", "server").lower()  # server | desktop
    DATABASE_URL: str = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'rnmedical.db'}")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "dev-secret-change-me")
    TOKEN_HOURS: int = int(os.getenv("TOKEN_HOURS", "12"))
    SUPERADMIN_USERNAME: str = os.getenv("SUPERADMIN_USERNAME", "superadmin")
    SUPERADMIN_PASSWORD: str = os.getenv("SUPERADMIN_PASSWORD", "Admin@123")
    CORS_ORIGINS: list = [o.strip() for o in os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
    AUTO_SYNC_MINUTES: int = int(os.getenv("AUTO_SYNC_MINUTES", "5"))
    FRONTEND_DIST: str = os.getenv("FRONTEND_DIST", str(BASE_DIR.parent / "frontend" / "dist"))
    MAX_RX_FILE_MB: int = int(os.getenv("MAX_RX_FILE_MB", "3"))

    @property
    def is_desktop(self) -> bool:
        return self.APP_MODE == "desktop"


settings = Settings()
