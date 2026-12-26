"""فرایند پشتیبانی: درخواست برای سرویس، بررسی مانیتورینگ، تحلیل و ثبت نتیجه."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..core import support_cases
from ..database import get_db
from ..models import TICKET_STATUS_LABELS, Employee, Service, SupportCheck, SupportTicket
from .common import require_permission, templates

router = APIRouter()


def _service_rows(db: Session) -> list[Service]:
    return db.query(Service).order_by(Service.code).limit(1000).all()


def _form_context(
    request: Request,
    db: Session,
    service: Service | None = None,
    subject: str = "",
    description: str = "",
    error: str = "",
) -> dict:
    return {
        "request": request,
        "services": _service_rows(db),
        "selected_service": service,
        "subject": subject,
        "description": description,
        "error": error,
    }


def _detail_context(
    request: Request,
    db: Session,
    ticket: SupportTicket,
    saved: str = "",
    checked: str = "",
    error: str = "",
) -> dict:
    checks = (
        db.query(SupportCheck)
        .filter(SupportCheck.ticket_id == ticket.id)
        .order_by(SupportCheck.id.desc())
        .all()
    )
    checks_payload = [
        {"check": check, "snapshot": support_cases.load_snapshot(check)} for check in checks
    ]
    latest = checks_payload[0] if checks_payload else None
    return {
        "request": request,
        "ticket": ticket,
        "service": ticket.service,
        "checks": checks_payload,
        "latest": latest,
        "analysis": latest["check"].analysis if latest else "",
        "history": support_cases.previous_tickets(
            db, ticket.service_id, exclude_id=ticket.id
        ),
        "statuses": TICKET_STATUS_LABELS,
        "saved": saved,
        "checked": checked,
        "error": error,
    }


@router.get("/support", response_class=HTMLResponse)
async def support_list(
    request: Request,
    status: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("support", "read")),
):
    query = db.query(SupportTicket)
    if status in TICKET_STATUS_LABELS:
        query = query.filter(SupportTicket.status == status)
    return templates.TemplateResponse(
        "support_list.html",
        {
            "request": request,
            "tickets": query.order_by(SupportTicket.id.desc()).limit(200).all(),
            "status": status,
            "statuses": TICKET_STATUS_LABELS,
        },
    )


@router.get("/support/new", response_class=HTMLResponse)
async def support_new(
    request: Request,
    service_id: int = 0,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("support", "write")),
):
    service = db.get(Service, service_id) if service_id else None
    return templates.TemplateResponse(
        "support_form.html", _form_context(request, db, service)
    )


@router.post("/support")
async def support_create(
    request: Request,
    service_id: int = Form(0),
    subject: str = Form(""),
    description: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("support", "write")),
):
    service = db.get(Service, service_id) if service_id else None
    if service is None:
        return templates.TemplateResponse(
            "support_form.html",
            _form_context(
                request, db, None, subject, description, "سرویس انتخاب‌شده معتبر نیست."
            ),
            status_code=400,
        )
    ticket = await support_cases.open_ticket(
        db, service, user, subject, description
    )
    return RedirectResponse(f"/support/{ticket.id}?checked=1", status_code=303)


@router.get("/support/{tid}", response_class=HTMLResponse)
async def support_detail(
    tid: int,
    request: Request,
    saved: str = "",
    checked: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("support", "read")),
):
    ticket = db.get(SupportTicket, tid)
    if ticket is None:
        raise HTTPException(404)
    return templates.TemplateResponse(
        "support_detail.html", _detail_context(request, db, ticket, saved, checked)
    )


@router.post("/support/{tid}/check")
async def support_recheck(
    tid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("support", "write")),
):
    ticket = db.get(SupportTicket, tid)
    if ticket is None:
        raise HTTPException(404)
    await support_cases.run_check(db, ticket, user)
    return RedirectResponse(f"/support/{tid}?checked=1", status_code=303)


@router.post("/support/{tid}/resolve")
async def support_resolve(
    tid: int,
    request: Request,
    result: str = Form(""),
    actions_taken: str = Form(""),
    status: str = Form("resolved"),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("support", "write")),
):
    ticket = db.get(SupportTicket, tid)
    if ticket is None:
        raise HTTPException(404)
    if not result.strip() and not actions_taken.strip():
        return templates.TemplateResponse(
            "support_detail.html",
            _detail_context(
                request,
                db,
                ticket,
                error="برای ثبت، نتیجه یا اقدام انجام‌شده را وارد کنید.",
            ),
            status_code=400,
        )
    support_cases.record_resolution(
        db, ticket, result, actions_taken, status, employee=user
    )
    return RedirectResponse(f"/support/{tid}?saved=1", status_code=303)
