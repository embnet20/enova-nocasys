"""نقطه ورود برنامه FastAPI — دستیار پشتیبانی مبتنی بر سرویس."""
from __future__ import annotations

import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .api.calls import router as calls_router
from .api.ip_manager import router as ip_manager_router
from .api.tickets import router as tickets_router
from .api.panels import router as panels_router
from .api.support import router as support_router
from .api.support_cases import router as support_cases_router
from .api.webhooks import router as webhooks_router
from .config import settings
from .core import ip_manager
from .core.auth import ensure_default_admin
from .core.permissions import ensure_default_group
from .core.tickets import ensure_defaults as ensure_ticket_defaults
from .database import SessionLocal, init_db

STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # تلاش مجدد تا آماده شدن دیتابیس
    for _ in range(30):
        try:
            init_db()
            db = SessionLocal()
            try:
                ensure_default_admin(db)
                ensure_default_group(db)
                ensure_ticket_defaults(db)
                ip_manager.ensure_defaults(db)
            finally:
                db.close()
            break
        except Exception:  # noqa: BLE001
            time.sleep(2)
    yield


app = FastAPI(title="Support Assistant", lifespan=lifespan)

app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, max_age=86400 * 7)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(panels_router)
app.include_router(ip_manager_router)
app.include_router(tickets_router)
app.include_router(support_router)
app.include_router(support_cases_router)
app.include_router(calls_router)
app.include_router(webhooks_router)
