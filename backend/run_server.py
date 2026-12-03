"""Entry point. Usage: python run_server.py [port] [--local] [--reload]
--local  : listen only on 127.0.0.1 (desktop app)
--reload : restart automatically when code changes (development)
"""
import sys

import uvicorn

if __name__ == "__main__":
    port = next((int(a) for a in sys.argv[1:] if a.isdigit()), 8000)
    host = "127.0.0.1" if "--local" in sys.argv else "0.0.0.0"
    if "--reload" in sys.argv:
        uvicorn.run("app.main:app", host=host, port=port, reload=True, reload_dirs=["app"], log_level="info")
    else:
        from app.main import app
        uvicorn.run(app, host=host, port=port, log_level="info")
