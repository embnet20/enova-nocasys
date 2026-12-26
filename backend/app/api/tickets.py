"""تیکت‌های مشتری: فهرست، ثبت، نظر، جابه‌جایی صف، وضعیت و ورک‌فلو."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core import ip_manager, permissions, tickets as tickets_core
from ..database import get_db
from ..models import (
    Customer,
    Employee,
    Service,
    Ticket,
    TicketAttachment,
    TicketQueue,
    TicketStatus,
)
from .common import require_admin, require_permission, templates

router = APIRouter()


def _can_write(user: Employee) -> bool:
    return permissions.has_permission(user, "tickets", "write")


async def _collect_attachments(files: list[UploadFile] | None) -> list[dict]:
    """خواندن فایل‌های ارسالی و ذخیرهٔ آن‌ها روی دیسک."""
    raw: list[tuple[str, str, bytes]] = []
    for upload in files or []:
        if upload is None or not upload.filename:
            continue
        data = await upload.read()
        if not data:
            continue
        if len(data) > tickets_core.MAX_ATTACHMENT_SIZE:
            raise ValueError(
                f"حجم فایل «{upload.filename}» بیشتر از ۱۰ مگابایت است"
            )
        raw.append((upload.filename, upload.content_type or "", data))
    return [
        tickets_core.save_attachment_bytes(data, filename, content_type)
        for filename, content_type, data in raw
    ]


def _form_context(
    db: Session,
    request: Request,
    user: Employee,
    values: dict,
    error: str = "",
) -> dict:
    return {
        "request": request,
        "customers": db.query(Customer).order_by(Customer.code).limit(2000).all(),
        "customer_services": ip_manager.customer_services_payload(db),
        "queues": tickets_core.accessible_queues(db, user, active_only=True),
        "statuses": tickets_core.statuses(db),
        "values": values,
        "error": error,
    }


def _detail_context(
    db: Session,
    request: Request,
    user: Employee,
    ticket: Ticket,
    saved: str = "",
    error: str = "",
) -> dict:
    # مقصد انتقال می‌تواند هر صف فعال سامانه باشد، نه فقط صف‌های عضو کاربر.
    move_queues = [
        queue
        for queue in tickets_core.all_queues(db, active_only=True)
        if queue.id != ticket.queue_id
    ]
    return {
        "request": request,
        "ticket": ticket,
        "timeline": tickets_core.timeline(ticket),
        "statuses": tickets_core.statuses(db),
        "move_queues": move_queues,
        "can_write": _can_write(user),
        "saved": saved,
        "error": error,
    }


def _load_ticket(db: Session, tid: int, user: Employee) -> Ticket:
    ticket = db.get(Ticket, tid)
    if ticket is None:
        raise HTTPException(404)
    if not tickets_core.can_access_ticket(db, ticket, user):
        raise HTTPException(403, detail="شما به این تیکت دسترسی ندارید")
    return ticket


# ---------- فهرست و ثبت تیکت ----------
@router.get("/tickets", response_class=HTMLResponse)
async def ticket_list(
    request: Request,
    queue_id: int = 0,
    status_id: int = 0,
    q: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("tickets", "read")),
):
    query = tickets_core.visible_tickets_query(db, user)
    if queue_id:
        query = query.filter(Ticket.queue_id == queue_id)
    if status_id:
        query = query.filter(Ticket.status_id == status_id)
    q = (q or "").strip()
    if q:
        query = query.filter(
            or_(Ticket.subject.ilike(f"%{q}%"), Ticket.description.ilike(f"%{q}%"))
        )
    return templates.TemplateResponse(
        "tickets.html",
        {
            "request": request,
            "tickets": query.order_by(Ticket.id.desc()).limit(300).all(),
            "queues": tickets_core.accessible_queues(db, user),
            "statuses": tickets_core.statuses(db),
            "queue_id": queue_id,
            "status_id": status_id,
            "q": q,
            "can_write": _can_write(user),
        },
    )


@router.get("/tickets/new", response_class=HTMLResponse)
async def ticket_new(
    request: Request,
    customer_id: int = 0,
    queue_id: int = 0,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("tickets", "write")),
):
    default = tickets_core.default_status(db)
    values = {
        "customer_id": customer_id or "",
        "service_id": "",
        "queue_id": queue_id or "",
        "status_id": default.id if default else "",
        "subject": "",
        "description": "",
    }
    return templates.TemplateResponse(
        "ticket_form.html", _form_context(db, request, user, values)
    )


@router.post("/tickets")
async def ticket_create(
    request: Request,
    customer_id: int = Form(0),
    service_id: int = Form(0),
    queue_id: int = Form(0),
    status_id: int = Form(0),
    subject: str = Form(""),
    description: str = Form(""),
    files: list[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("tickets", "write")),
):
    values = {
        "customer_id": customer_id or "",
        "service_id": service_id or "",
        "queue_id": queue_id or "",
        "status_id": status_id or "",
        "subject": subject,
        "description": description,
    }
    customer = db.get(Customer, customer_id) if customer_id else None
    queue = db.get(TicketQueue, queue_id) if queue_id else None
    status = db.get(TicketStatus, status_id) if status_id else None

    def fail(message: str):
        return templates.TemplateResponse(
            "ticket_form.html",
            _form_context(db, request, user, values, message),
            status_code=400,
        )

    if customer is None:
        return fail("مشتری انتخاب‌شده معتبر نیست.")
    if service_id:
        service = db.get(Service, service_id)
        if service is None or service.customer_id != customer.id:
            return fail("سرویس انتخاب‌شده متعلق به این مشتری نیست.")
    allowed_queue_ids = {
        row.id for row in tickets_core.accessible_queues(db, user, active_only=True)
    }
    if queue is None or queue.id not in allowed_queue_ids:
        return fail("صف انتخاب‌شده برای شما قابل دسترسی نیست.")
    if status is None:
        return fail("وضعیت انتخاب‌شده معتبر نیست.")
    try:
        attachments = await _collect_attachments(files)
        ticket = tickets_core.create_ticket(
            db,
            customer,
            queue,
            status,
            user,
            subject,
            description,
            service_id=service_id,
            attachments=attachments,
        )
    except ValueError as exc:
        return fail(str(exc))
    return RedirectResponse(f"/tickets/{ticket.id}?saved=1", status_code=303)


# ---------- پیوست‌ها ----------
@router.get("/tickets/attachments/{aid}")
async def ticket_attachment_download(
    aid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("tickets", "read")),
):
    attachment = db.get(TicketAttachment, aid)
    if attachment is None:
        raise HTTPException(404)
    ticket = db.get(Ticket, attachment.ticket_id)
    if ticket is None or not tickets_core.can_access_ticket(db, ticket, user):
        raise HTTPException(403, detail="شما به این تیکت دسترسی ندارید")
    path = tickets_core.attachment_file_path(attachment)
    if not path.is_file():
        raise HTTPException(404, detail="فایل ضمیمه پیدا نشد")
    return FileResponse(
        path,
        media_type=attachment.content_type or "application/octet-stream",
        filename=attachment.filename,
    )


# ---------- جزئیات و ورک‌فلو ----------
@router.get("/tickets/{tid}", response_class=HTMLResponse)
async def ticket_detail(
    tid: int,
    request: Request,
    saved: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("tickets", "read")),
):
    ticket = _load_ticket(db, tid, user)
    return templates.TemplateResponse(
        "ticket_detail.html",
        _detail_context(db, request, user, ticket, saved=saved, error=error),
    )


@router.post("/tickets/{tid}/comment")
async def ticket_comment(
    tid: int,
    body: str = Form(""),
    files: list[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("tickets", "write")),
):
    ticket = _load_ticket(db, tid, user)
    try:
        attachments = await _collect_attachments(files)
        tickets_core.add_comment(db, ticket, user, body, attachments=attachments)
    except ValueError as exc:
        return RedirectResponse(
            f"/tickets/{tid}?error={quote(str(exc))}", status_code=303
        )
    return RedirectResponse(f"/tickets/{tid}?saved=1", status_code=303)


@router.post("/tickets/{tid}/move")
async def ticket_move(
    tid: int,
    queue_id: int = Form(0),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("tickets", "write")),
):
    ticket = _load_ticket(db, tid, user)
    queue = db.get(TicketQueue, queue_id) if queue_id else None
    allowed_ids = {row.id for row in tickets_core.all_queues(db, active_only=True)}
    if queue is None or queue.id not in allowed_ids:
        return RedirectResponse(
            f"/tickets/{tid}?error={quote('صف انتخاب‌شده برای شما قابل دسترسی نیست.')}",
            status_code=303,
        )
    try:
        tickets_core.move_queue(db, ticket, user, queue)
    except ValueError as exc:
        return RedirectResponse(
            f"/tickets/{tid}?error={quote(str(exc))}", status_code=303
        )
    return RedirectResponse(f"/tickets/{tid}?saved=1", status_code=303)


@router.post("/tickets/{tid}/status")
async def ticket_status(
    tid: int,
    status_id: int = Form(0),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("tickets", "write")),
):
    ticket = _load_ticket(db, tid, user)
    status = db.get(TicketStatus, status_id) if status_id else None
    if status is None:
        return RedirectResponse(
            f"/tickets/{tid}?error={quote('وضعیت انتخاب‌شده معتبر نیست.')}",
            status_code=303,
        )
    try:
        tickets_core.change_status(db, ticket, user, status)
    except ValueError as exc:
        return RedirectResponse(
            f"/tickets/{tid}?error={quote(str(exc))}", status_code=303
        )
    return RedirectResponse(f"/tickets/{tid}?saved=1", status_code=303)


# ---------- تنظیمات تیکت (مدیر سامانه) ----------
def _member_ids(form) -> list[int]:
    ids: list[int] = []
    for value in form.getlist("member_ids"):
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue
    return ids


def _settings_redirect(error: str = "") -> RedirectResponse:
    if error:
        return RedirectResponse(
            f"/admin/ticket-settings?error={quote(error)}", status_code=303
        )
    return RedirectResponse("/admin/ticket-settings?saved=1", status_code=303)


@router.get("/admin/ticket-settings", response_class=HTMLResponse)
async def ticket_settings(
    request: Request,
    saved: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    return templates.TemplateResponse(
        "ticket_settings.html",
        {
            "request": request,
            "queues": db.query(TicketQueue).order_by(TicketQueue.id).all(),
            "statuses": tickets_core.statuses(db),
            "employees": db.query(Employee)
            .filter(Employee.active.is_(True))
            .order_by(Employee.username)
            .all(),
            "colors": tickets_core.STATUS_COLORS,
            "saved": saved,
            "error": error,
        },
    )


@router.post("/admin/ticket-settings/queues")
async def queue_create(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    form = await request.form()
    try:
        tickets_core.create_queue(
            db,
            str(form.get("name", "")),
            str(form.get("description", "")),
            _member_ids(form),
        )
    except ValueError as exc:
        return _settings_redirect(str(exc))
    return _settings_redirect()


@router.post("/admin/ticket-settings/queues/{qid}/update")
async def queue_update(
    qid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    queue = db.get(TicketQueue, qid)
    if queue is None:
        raise HTTPException(404)
    form = await request.form()
    try:
        tickets_core.update_queue(
            db,
            queue,
            str(form.get("name", "")),
            str(form.get("description", "")),
            bool(form.get("active")),
            _member_ids(form),
        )
    except ValueError as exc:
        return _settings_redirect(str(exc))
    return _settings_redirect()


@router.post("/admin/ticket-settings/queues/{qid}/delete")
async def queue_delete(
    qid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    queue = db.get(TicketQueue, qid)
    if queue is None:
        raise HTTPException(404)
    try:
        tickets_core.delete_queue(db, queue)
    except ValueError as exc:
        return _settings_redirect(str(exc))
    return _settings_redirect()


@router.post("/admin/ticket-settings/statuses")
async def status_create(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    form = await request.form()
    try:
        tickets_core.create_status(
            db,
            str(form.get("name", "")),
            str(form.get("color", "gray")),
            bool(form.get("is_closed")),
        )
    except ValueError as exc:
        return _settings_redirect(str(exc))
    return _settings_redirect()


@router.post("/admin/ticket-settings/statuses/{sid}/update")
async def status_update(
    sid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    status = db.get(TicketStatus, sid)
    if status is None:
        raise HTTPException(404)
    form = await request.form()
    try:
        tickets_core.update_status(
            db,
            status,
            str(form.get("name", "")),
            str(form.get("color", "gray")),
            bool(form.get("is_closed")),
        )
    except ValueError as exc:
        return _settings_redirect(str(exc))
    return _settings_redirect()


@router.post("/admin/ticket-settings/statuses/{sid}/delete")
async def status_delete(
    sid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    status = db.get(TicketStatus, sid)
    if status is None:
        raise HTTPException(404)
    try:
        tickets_core.delete_status(db, status)
    except ValueError as exc:
        return _settings_redirect(str(exc))
    return _settings_redirect()
