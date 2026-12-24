"""زیرساخت مشترک مسیرها: قالب‌ها، برچسب‌ها و کنترل دسترسی نقش‌محور."""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from ..config import settings
from ..core import customers, jalali, services
from ..core.auth import ROLE_LABELS
from ..database import get_db
from ..models import Employee

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "web" / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.globals["AUTH_ENABLED"] = True
templates.env.globals["SITE_NAME"] = settings.site_name
templates.env.globals["ROLE_LABELS"] = ROLE_LABELS
templates.env.globals["CUSTOMER_TYPE_LABELS"] = customers.TYPE_LABELS
templates.env.globals["CUSTOMER_STATUS_LABELS"] = customers.STATUS_LABELS
templates.env.globals["GENDER_LABELS"] = customers.GENDER_LABELS
templates.env.filters["jalali"] = jalali.format_jalali
templates.env.filters["jalali_datetime"] = lambda value: jalali.format_jalali(
    value, with_time=True
)


def _inject_user(request: Request) -> dict:
    return {"current_user": getattr(request.state, "user", None)}


templates.context_processors.append(_inject_user)


def home_for(user: Employee | None) -> str:
    if user is None:
        return "/login"
    return "/admin" if user.role == "admin" else "/agent"


async def get_current_user(
    request: Request, db: Session = Depends(get_db)
) -> Employee | None:
    employee_id = request.session.get("employee_id")
    user = db.get(Employee, employee_id) if employee_id else None
    if user is not None and not user.active:
        user = None
    request.state.user = user
    return user


async def require_staff(user: Employee | None = Depends(get_current_user)) -> Employee:
    if user is None:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user


async def require_admin(user: Employee = Depends(require_staff)) -> Employee:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="این بخش فقط برای مدیر سامانه است")
    return user
