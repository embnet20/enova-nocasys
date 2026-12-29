"""ماژول تماس تلفنی: وب‌سرویس ایزابل، پاپ‌آپ تماس، ثبت تماس و پروفایل کاربر."""
from __future__ import annotations

import hmac
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..config import settings
from ..core import calls as calls_core
from ..core import ip_manager, permissions, support_cases
from ..core.jalali import format_jalali
from ..database import get_db
from ..models import (
    CALL_STATUS_LABELS,
    TICKET_STATUS_LABELS,
    CallQueue,
    Customer,
    Employee,
    PhoneCall,
    SupportCheck,
)
from .common import (
    get_current_user,
    require_admin,
    require_staff,
    templates,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# وب‌سرویس دریافت تماس از ایزابل
# ---------------------------------------------------------------------------
async def _call_payload(request: Request) -> dict:
    """پارامترهای ورودی وب‌سرویس: query string و بدنهٔ JSON یا فرم."""
    payload: dict = {key: value for key, value in request.query_params.items()}
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        try:
            data = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail="JSON نامعتبر است") from None
        if isinstance(data, dict):
            payload.update({str(key): value for key, value in data.items()})
        return payload
    if request.method == "POST":
        form = await request.form()
        payload.update({key: form.get(key, "") for key in form.keys()})
    return payload


def _form_int(value: str, default: int = 0) -> int:
    """تبدیل فیلد فرم متنی به عدد؛ مقدار خالی یا نامعتبر به پیش‌فرض برمی‌گردد."""
    digits = calls_core.clean_digits(value)
    return int(digits) if digits else default


def _incoming_payload_value(payload: dict, *keys: str) -> str:
    for key in keys:
        value = payload.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


@router.api_route("/api/calls/incoming", methods=["GET", "POST"])
async def incoming_call(request: Request, db: Session = Depends(get_db)):
    """دریافت تماس ورودی: پارامترهای caller (شماره تماس‌گیرنده) و queue (شماره صف)."""
    payload = await _call_payload(request)
    expected = (settings.call_api_key or "").strip()
    if expected:
        token = (
            _incoming_payload_value(payload, "token", "api_key")
            or (request.headers.get("x-api-key") or "").strip()
        )
        if not token or not hmac.compare_digest(token, expected):
            raise HTTPException(status_code=403, detail="توکن وب‌سرویس تماس نامعتبر است")
    caller = _incoming_payload_value(payload, "caller", "from", "number", "caller_id")
    queue_number = _incoming_payload_value(payload, "queue", "queue_number")
    external_id = _incoming_payload_value(payload, "uniqueid", "external_id", "call_id")
    try:
        call = calls_core.receive_incoming_call(db, caller, queue_number, external_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {
        "ok": True,
        "call_id": call.id,
        "status": call.status,
        "customer_matched": call.customer_id is not None,
        "customer_name": call.customer.display_name if call.customer else "",
        "service_matched": call.service_id is not None,
        "service_code": call.service.code if call.service else "",
        "queue_matched": call.call_queue_id is not None,
        "queue_name": call.call_queue.name if call.call_queue else "",
    }


# ---------------------------------------------------------------------------
# پاپ‌آپ تماس در پنل
# ---------------------------------------------------------------------------
def _pending_call_json(call: PhoneCall) -> dict:
    customer = call.customer
    return {
        "id": call.id,
        "caller_number": call.caller_number,
        "customer_matched": customer is not None,
        "customer_id": customer.id if customer else None,
        "customer_name": customer.display_name if customer else "",
        "customer_code": customer.code if customer else "",
        "queue_name": call.call_queue.name if call.call_queue else "",
        "queue_number": call.call_queue.number if call.call_queue else call.queue_number,
        "created_at": format_jalali(call.created_at, with_time=True),
    }


@router.get("/api/calls/pending")
async def pending_calls(
    db: Session = Depends(get_db),
    user: Employee | None = Depends(get_current_user),
):
    if user is None:
        raise HTTPException(status_code=401, detail="ورود لازم است")
    rows = calls_core.pending_calls(db, user)
    return JSONResponse({"ok": True, "calls": [_pending_call_json(call) for call in rows]})


# ---------------------------------------------------------------------------
# صفحهٔ ثبت تماس و فهرست/گزارش تماس‌ها
# ---------------------------------------------------------------------------
def _load_call(db: Session, cid: int, user: Employee) -> PhoneCall:
    call = db.get(PhoneCall, cid)
    if call is None:
        raise HTTPException(404)
    if not calls_core.user_can_handle_call(user, call):
        raise HTTPException(403, detail="شما به این تماس دسترسی ندارید")
    return call


def _call_context(
    request: Request,
    db: Session,
    user: Employee,
    call: PhoneCall,
    saved: str = "",
    checked: str = "",
    error: str = "",
) -> dict:
    ticket = call.support_ticket
    checks_payload: list[dict] = []
    latest = None
    if ticket is not None:
        checks = (
            db.query(SupportCheck)
            .filter(SupportCheck.ticket_id == ticket.id)
            .order_by(SupportCheck.id.desc())
            .all()
        )
        checks_payload = [
            {"check": check, "snapshot": support_cases.load_snapshot(check)}
            for check in checks
        ]
        latest = checks_payload[0] if checks_payload else None
    customer = call.customer
    customers = (
        db.query(Customer).order_by(Customer.code).limit(2000).all()
        if call.status == "answered"
        else []
    )
    return {
        "request": request,
        "call": call,
        "customer": customer,
        "services": customer.services if customer is not None else [],
        "ticket": ticket,
        "checks": checks_payload,
        "latest": latest,
        "analysis": latest["check"].analysis if latest else "",
        "customers": customers,
        "statuses": TICKET_STATUS_LABELS,
        "call_statuses": CALL_STATUS_LABELS,
        "can_support": permissions.has_permission(user, "support", "write"),
        "saved": saved,
        "checked": checked,
        "error": error,
    }


@router.get("/api/calls/match")
async def match_caller(
    caller: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    """تطبیق شماره تماس‌گیرنده با رابط سرویس/مشتری برای پیش‌انتخاب در فرم ثبت تماس."""
    customer, service = calls_core.look_up_caller(db, caller)
    return {
        "ok": True,
        "customer_id": customer.id if customer else None,
        "customer_name": customer.display_name if customer else "",
        "service_id": service.id if service else None,
        "service_code": service.code if service else "",
    }


@router.get("/calls", response_class=HTMLResponse)
async def call_list(
    request: Request,
    status: str = "",
    queue_id: int = 0,
    employee_id: int = 0,
    q: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    query = calls_core.visible_calls_query(db, user)
    if status in CALL_STATUS_LABELS:
        query = query.filter(PhoneCall.status == status)
    if queue_id:
        query = query.filter(PhoneCall.call_queue_id == queue_id)
    if employee_id and user.role == "admin":
        query = query.filter(PhoneCall.employee_id == employee_id)
    q = (q or "").strip()
    if q:
        query = query.filter(
            or_(
                PhoneCall.caller_number.ilike(f"%{q}%"),
                PhoneCall.raw_caller.ilike(f"%{q}%"),
                PhoneCall.summary.ilike(f"%{q}%"),
            )
        )
    stats = {
        "total": query.count(),
        "completed": query.filter(PhoneCall.status == "completed").count(),
        "with_ticket": query.filter(PhoneCall.support_ticket_id.isnot(None)).count(),
    }
    if user.role == "admin":
        queues = calls_core.call_queues(db)
        employees = db.query(Employee).order_by(Employee.username).all()
    else:
        own_queue = calls_core.user_call_queue(user)
        queues = [own_queue] if own_queue is not None else []
        employees = []
    return templates.TemplateResponse(
        "calls.html",
        {
            "request": request,
            "calls": query.order_by(PhoneCall.id.desc()).limit(300).all(),
            "stats": stats,
            "statuses": CALL_STATUS_LABELS,
            "queues": queues,
            "employees": employees,
            "status": status,
            "queue_id": queue_id,
            "employee_id": employee_id,
            "q": q,
            "error": error,
        },
    )


@router.get("/calls/manual", response_class=HTMLResponse)
async def call_manual_page(
    request: Request,
    saved: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    return templates.TemplateResponse(
        "call_manual.html",
        {
            "request": request,
            "customers": db.query(Customer).order_by(Customer.code).limit(2000).all(),
            "customer_services": ip_manager.customer_services_payload(db),
            "saved": saved,
            "error": error,
        },
    )


@router.post("/calls/manual")
async def call_manual_create(
    caller: str = Form(""),
    customer_id: str = Form(""),
    service_id: str = Form(""),
    summary: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    try:
        calls_core.create_manual_call(
            db,
            user,
            caller,
            _form_int(customer_id) or None,
            _form_int(service_id) or None,
            summary,
        )
    except ValueError as exc:
        return RedirectResponse(
            f"/calls/manual?error={quote(str(exc))}", status_code=303
        )
    return RedirectResponse("/calls/manual?saved=1", status_code=303)


@router.get("/calls/{cid}", response_class=HTMLResponse)
async def call_detail(
    cid: int,
    request: Request,
    saved: str = "",
    checked: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    call = _load_call(db, cid, user)
    if call.status == "ringing":
        try:
            call = calls_core.receive_call(db, call, user)
        except ValueError as exc:
            return RedirectResponse(
                f"/calls?error={quote(str(exc))}", status_code=303
            )
    return templates.TemplateResponse(
        "call_detail.html",
        _call_context(request, db, user, call, saved=saved, checked=checked),
    )


@router.post("/calls/{cid}/receive")
async def call_receive(
    cid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    call = db.get(PhoneCall, cid)
    if call is None:
        raise HTTPException(404)
    try:
        calls_core.receive_call(db, call, user)
    except ValueError as exc:
        return RedirectResponse(f"/calls?error={quote(str(exc))}", status_code=303)
    return RedirectResponse(f"/calls/{cid}", status_code=303)


def _render_call_error(
    request: Request,
    db: Session,
    user: Employee,
    call: PhoneCall,
    message: str,
    status_code: int = 400,
):
    return templates.TemplateResponse(
        "call_detail.html",
        _call_context(request, db, user, call, error=message),
        status_code=status_code,
    )


@router.post("/calls/{cid}/customer")
async def call_customer(
    cid: int,
    request: Request,
    customer_id: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    call = _load_call(db, cid, user)
    try:
        calls_core.assign_customer(db, call, _form_int(customer_id) or None)
    except ValueError as exc:
        return _render_call_error(request, db, user, call, str(exc))
    return RedirectResponse(f"/calls/{cid}", status_code=303)


@router.post("/calls/{cid}/support")
async def call_support(
    cid: int,
    request: Request,
    service_id: str = Form(""),
    summary: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    call = _load_call(db, cid, user)
    if not permissions.has_permission(user, "support", "write"):
        return _render_call_error(
            request,
            db,
            user,
            call,
            "برای ثبت درخواست پشتیبانی به دسترسی نوشتن پشتیبانی نیاز دارید.",
            status_code=403,
        )
    try:
        await calls_core.create_support_for_call(
            db, call, _form_int(service_id), summary, user
        )
    except ValueError as exc:
        return _render_call_error(request, db, user, call, str(exc))
    return RedirectResponse(f"/calls/{cid}?checked=1", status_code=303)


@router.post("/calls/{cid}/finish")
async def call_finish(
    cid: int,
    request: Request,
    service_id: str = Form(""),
    summary: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    call = _load_call(db, cid, user)
    try:
        calls_core.finish_call(db, call, _form_int(service_id) or None, summary)
    except ValueError as exc:
        return _render_call_error(request, db, user, call, str(exc))
    return RedirectResponse(f"/calls/{cid}?saved=1", status_code=303)


@router.post("/calls/{cid}/resolve")
async def call_resolve(
    cid: int,
    request: Request,
    result: str = Form(""),
    actions_taken: str = Form(""),
    summary: str = Form(""),
    status: str = Form("resolved"),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    call = _load_call(db, cid, user)
    try:
        calls_core.resolve_call(
            db, call, result, actions_taken, summary, status, user
        )
    except ValueError as exc:
        return _render_call_error(request, db, user, call, str(exc))
    return RedirectResponse(f"/calls/{cid}?saved=1", status_code=303)


@router.post("/calls/{cid}/check")
async def call_recheck(
    cid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    call = _load_call(db, cid, user)
    ticket = call.support_ticket
    if ticket is None:
        return _render_call_error(
            request, db, user, call, "برای این تماس درخواست پشتیبانی ثبت نشده است."
        )
    if not permissions.has_permission(user, "support", "write"):
        return _render_call_error(
            request,
            db,
            user,
            call,
            "برای بررسی مجدد مانیتورینگ به دسترسی نوشتن پشتیبانی نیاز دارید.",
            status_code=403,
        )
    await support_cases.run_check(db, ticket, user)
    return RedirectResponse(f"/calls/{cid}?checked=1", status_code=303)


# ---------------------------------------------------------------------------
# پروفایل کاربر و ثبت تماس دستی
# ---------------------------------------------------------------------------
@router.get("/profile", response_class=HTMLResponse)
async def profile_page(
    request: Request,
    saved: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_staff),
):
    my_calls = (
        db.query(PhoneCall)
        .filter(PhoneCall.employee_id == user.id)
        .order_by(PhoneCall.id.desc())
        .limit(100)
        .all()
    )
    return templates.TemplateResponse(
        "profile.html",
        {
            "request": request,
            "profile_user": user,
            "call_queue": calls_core.user_call_queue(user),
            "my_calls": my_calls,
            "ticket_calls_count": sum(1 for c in my_calls if c.support_ticket_id),
            "saved": saved,
            "error": error,
        },
    )


# ---------------------------------------------------------------------------
# تنظیمات تماس (مدیر سامانه)
# ---------------------------------------------------------------------------
def _settings_redirect(error: str = "") -> RedirectResponse:
    if error:
        return RedirectResponse(
            f"/admin/call-settings?error={quote(error)}", status_code=303
        )
    return RedirectResponse("/admin/call-settings?saved=1", status_code=303)


@router.get("/admin/call-settings", response_class=HTMLResponse)
async def call_settings(
    request: Request,
    saved: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    return templates.TemplateResponse(
        "call_settings.html",
        {
            "request": request,
            "queues": db.query(CallQueue).order_by(CallQueue.number).all(),
            "api_key_configured": settings.call_api_key_configured,
            "incoming_url": str(request.url_for("incoming_call")),
            "saved": saved,
            "error": error,
        },
    )


@router.post("/admin/call-settings/queues")
async def call_queue_create(
    name: str = Form(""),
    number: str = Form(""),
    description: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    try:
        calls_core.create_call_queue(db, name, number, description)
    except ValueError as exc:
        return _settings_redirect(str(exc))
    return _settings_redirect()


@router.post("/admin/call-settings/queues/{qid}/update")
async def call_queue_update(
    qid: int,
    name: str = Form(""),
    number: str = Form(""),
    description: str = Form(""),
    active: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    queue = db.get(CallQueue, qid)
    if queue is None:
        raise HTTPException(404)
    try:
        calls_core.update_call_queue(
            db, queue, name, number, description, bool(active)
        )
    except ValueError as exc:
        return _settings_redirect(str(exc))
    return _settings_redirect()


@router.post("/admin/call-settings/queues/{qid}/delete")
async def call_queue_delete(
    qid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    queue = db.get(CallQueue, qid)
    if queue is None:
        raise HTTPException(404)
    try:
        calls_core.delete_call_queue(db, queue)
    except ValueError as exc:
        return _settings_redirect(str(exc))
    return _settings_redirect()
