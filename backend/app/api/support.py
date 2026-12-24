"""اتصال‌های بیرونی و گفتگوی مدل: PRTG، هوش مصنوعی و تلگرام."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..core import assistant
from ..database import get_db
from ..integrations.ai import ai
from ..integrations.prtg import prtg
from ..integrations.telegram import telegram
from ..models import Employee
from .common import require_permission, templates

router = APIRouter()


# ---------- وضعیت و تست اتصال‌ها ----------
@router.get("/admin/integrations", response_class=HTMLResponse)
async def admin_integrations(
    request: Request,
    msg: str = "",
    ok: str = "",
    user: Employee = Depends(require_permission("integrations", "read")),
):
    return templates.TemplateResponse(
        "integrations.html",
        {
            "request": request,
            "msg": msg,
            "msg_ok": ok == "1",
            "prtg_configured": prtg.configured,
            "prtg_url": prtg.base_url,
            "prtg_auth": prtg.auth_label,
            "ai_configured": ai.configured,
            "ai_model": ai.model,
            "ai_endpoint": ai.endpoint if ai.configured else "",
            "telegram_configured": telegram.configured,
            "telegram_targets": len(telegram.chat_ids),
            "webhook_path": f"/api/telegram/webhook/{telegram.webhook_secret()}",
            "site_name": settings.site_name,
        },
    )


async def _run_test(kind: str) -> dict:
    if kind == "prtg":
        return await prtg.test()
    if kind == "ai":
        return await ai.test()
    if kind == "telegram":
        return await telegram.test()
    return {"ok": False, "message": "نوع تست نامعتبر است"}


@router.post("/admin/integrations/test/{kind}")
async def admin_integrations_test(
    kind: str, user: Employee = Depends(require_permission("integrations", "write"))
):
    result = await _run_test(kind)
    flag = "1" if result.get("ok") else "0"
    message = quote(str(result.get("message") or ""))
    return RedirectResponse(
        f"/admin/integrations?msg={message}&ok={flag}", status_code=303
    )


# ---------- گفتگو با مدل ----------
def _chat_page(
    request: Request, db: Session, user: Employee, error: str = ""
) -> HTMLResponse:
    base = "/admin" if user.role == "admin" else "/agent"
    return templates.TemplateResponse(
        "chat.html",
        {
            "request": request,
            "messages": assistant.history(db, user),
            "error": error,
            "base": base,
            "chat_path": f"{base}/chat",
            "ai_configured": ai.configured,
        },
    )


@router.get("/admin/chat", response_class=HTMLResponse)
async def admin_chat(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("chat", "read")),
):
    return _chat_page(request, db, user)


@router.post("/admin/chat")
async def admin_chat_send(
    request: Request,
    message: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("chat", "write")),
):
    error = ""
    try:
        await assistant.ask(db, user, message)
    except ValueError as exc:
        error = str(exc)
    return _chat_page(request, db, user, error)


@router.get("/agent/chat", response_class=HTMLResponse)
async def agent_chat(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("chat", "read")),
):
    return _chat_page(request, db, user)


@router.post("/agent/chat")
async def agent_chat_send(
    request: Request,
    message: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("chat", "write")),
):
    error = ""
    try:
        await assistant.ask(db, user, message)
    except ValueError as exc:
        error = str(exc)
    return _chat_page(request, db, user, error)
