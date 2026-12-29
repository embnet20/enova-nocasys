"""زیرساخت مشترک مسیرها: قالب‌ها، برچسب‌ها و کنترل دسترسی نقش‌محور."""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from ..config import settings
from ..core import customers, jalali, permissions, services
from ..core.auth import ROLE_LABELS
from ..database import get_db
from ..models import Employee

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "web" / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.globals["AUTH_ENABLED"] = True
templates.env.globals["SITE_NAME"] = settings.site_name
templates.env.globals["ROLE_LABELS"] = ROLE_LABELS
templates.env.globals["MENU_LABELS"] = permissions.MENU_LABELS
templates.env.globals["LEVEL_LABELS"] = permissions.LEVEL_LABELS
templates.env.globals["CUSTOMER_TYPE_LABELS"] = customers.TYPE_LABELS
templates.env.globals["CUSTOMER_STATUS_LABELS"] = customers.STATUS_LABELS
templates.env.globals["GENDER_LABELS"] = customers.GENDER_LABELS
templates.env.filters["jalali"] = jalali.format_jalali
templates.env.filters["jalali_datetime"] = lambda value: jalali.format_jalali(
    value, with_time=True
)


def _call_popup_enabled(user: Employee | None) -> bool:
    """پاپ‌آپ تماس برای مدیر سامانه و کارمندانی که گروهشان صف تماس دارد فعال است."""
    if user is None:
        return False
    if user.role == "admin":
        return True
    queue = user.group.call_queue if user.group is not None else None
    return bool(queue is not None and queue.active)


def _inject_user(request: Request) -> dict:
    user = getattr(request.state, "user", None)
    label = ""
    if user is not None:
        if user.role == "admin":
            label = ROLE_LABELS.get("admin", "مدیر سامانه")
        elif user.group is not None:
            label = user.group.name
        else:
            label = ROLE_LABELS.get(user.role, user.role)
    return {
        "current_user": user,
        "perms": getattr(request.state, "perms", {}) or {},
        "user_label": label,
        "call_popup_enabled": _call_popup_enabled(user),
    }


templates.context_processors.append(_inject_user)


def home_for(user: Employee | None) -> str:
    if user is None:
        return "/login"
    if user.role == "admin":
        return "/admin"
    perms = permissions.permissions_for(user)
    order = [
        ("dashboard", "/agent"),
        ("tickets", "/tickets"),
        ("support", "/support"),
        ("customers", "/agent/customers"),
        ("services", "/agent/services"),
        ("ip_manager", "/ip-manager"),
        ("pop_sites", "/agent/pop-sites"),
        ("reports", "/admin/reports"),
        ("chat", "/agent/chat"),
        ("integrations", "/admin/integrations"),
    ]
    for menu, url in order:
        if perms.get(menu) in ("read", "write"):
            return url
    return "/agent"


async def get_current_user(
    request: Request, db: Session = Depends(get_db)
) -> Employee | None:
    employee_id = request.session.get("employee_id")
    user = db.get(Employee, employee_id) if employee_id else None
    if user is not None and not user.active:
        user = None
    request.state.user = user
    request.state.perms = permissions.permissions_for(user) if user else {}
    return user


async def require_staff(user: Employee | None = Depends(get_current_user)) -> Employee:
    if user is None:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user


async def require_admin(user: Employee = Depends(require_staff)) -> Employee:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="این بخش فقط برای مدیر سامانه است")
    return user


def require_permission(menu: str, level: str = "read"):
    """وابستگی دسترسی: کاربر باید دسترسی خواندن یا نوشتن این منو را داشته باشد."""

    async def dependency(user: Employee | None = Depends(get_current_user)) -> Employee:
        if user is None:
            raise HTTPException(status_code=303, headers={"Location": "/login"})
        if not permissions.has_permission(user, menu, level):
            raise HTTPException(status_code=403, detail="شما به این بخش دسترسی ندارید")
        return user

    return dependency
