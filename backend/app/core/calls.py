"""ماژول تماس تلفنی: دریافت Caller ID از ایزابل، پاپ‌آپ تماس و ثبت تماس/پشتیبانی.

هر تماس ورودی با «شماره تماس‌گیرنده» و «شماره صف» از وب‌سرویس ایزابل ثبت می‌شود.
شمارهٔ صف در تنظیمات تماس به یک صف و در گروه‌های کاربری به گروه کارمندان وصل
می‌شود؛ پاپ‌آپ هر تماس فقط برای کارمندان گروه همان صف نمایش داده می‌شود.
شمارهٔ تماس‌گیرنده با شماره‌های ثبت‌شدهٔ مشتریان تطبیق داده می‌شود و اگر پیدا نشود
تماس به‌عنوان «شماره ناشناس» نمایش داده می‌شود. کارمند پس از «گرفتن تماس» می‌تواند
مشتری و سرویس را انتخاب کند، فقط خلاصهٔ مکالمه را ثبت و تماس را خاتمه دهد، یا
درخواست پشتیبانی همان سرویس را ثبت و وضعیت مانیتورینگ آن را ببیند و نتیجه را ثبت کند.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    CallQueue,
    Customer,
    Employee,
    PhoneCall,
    Service,
    ServiceContact,
    SupportTicket,
    UserGroup,
    utcnow,
)

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


# ---------------------------------------------------------------------------
# یکدست‌سازی و تطبیق شماره تلفن
# ---------------------------------------------------------------------------
def clean_digits(value) -> str:
    """فقط ارقام لاتین را برمی‌گرداند (ارقام فارسی/عربی هم تبدیل می‌شوند)."""
    text = str(value or "").translate(_DIGITS)
    return "".join(ch for ch in text if ch.isdigit())


def normalize_phone(raw) -> str:
    """شماره تلفن را یکدست می‌کند: پیشوند ۰۰۹۸/۹۸ به ۰ تبدیل می‌شود."""
    digits = clean_digits(raw)
    if digits.startswith("0098"):
        digits = "0" + digits[4:]
    elif digits.startswith("98") and len(digits) > 10:
        digits = "0" + digits[2:]
    return digits


def _phone_forms(digits: str) -> set[str]:
    """شکل‌های معتبر یک شماره برای تطبیق (با/بدون صفر ابتدایی و کد کشور)."""
    forms = {digits}
    if not digits:
        return forms
    local = digits[1:] if digits.startswith("0") else digits
    if local:
        forms.update({local, "0" + local, "98" + local})
    return forms


def find_service_by_contact_phone(db: Session, raw) -> Service | None:
    """سرویسی که شماره تماس‌گیرنده با شماره یکی از رابط‌های آن یکسان است."""
    caller = normalize_phone(raw)
    if not caller:
        return None
    target = _phone_forms(caller)
    for contact in db.query(ServiceContact).order_by(ServiceContact.id).all():
        norm = normalize_phone(contact.phone)
        if norm and (_phone_forms(norm) & target):
            return contact.service
    return None


def clean_queue_number(value) -> str:
    """شماره صف تماس را یکدست می‌کند (ارقام لاتین، بدون فاصله و خط تیره)."""
    text = str(value or "").translate(_DIGITS).strip()
    return "".join(ch for ch in text if ch.isdigit() or ch.isalpha())


def find_customer_by_phone(db: Session, raw) -> Customer | None:
    """جستجوی مشتری بر اساس شماره تماس‌گیرنده در شماره‌های ثبت‌شدهٔ مشتری."""
    caller = normalize_phone(raw)
    if not caller:
        return None
    forms = sorted(_phone_forms(caller))
    rows = (
        db.query(Customer)
        .filter(
            or_(
                Customer.phone.in_(forms),
                Customer.mobile.in_(forms),
                Customer.work_phone.in_(forms),
            )
        )
        .order_by(Customer.id)
        .all()
    )
    if rows:
        return next((row for row in rows if row.status == "active"), rows[0])
    target = _phone_forms(caller)
    for customer in db.query(Customer).order_by(Customer.id).all():
        for value in (customer.mobile, customer.phone, customer.work_phone):
            norm = normalize_phone(value)
            if norm and (_phone_forms(norm) & target):
                return customer
    return None


# ---------------------------------------------------------------------------
# صف تماس و دسترسی کاربران
# ---------------------------------------------------------------------------
def call_queues(db: Session, active_only: bool = False) -> list[CallQueue]:
    query = db.query(CallQueue)
    if active_only:
        query = query.filter(CallQueue.active.is_(True))
    return query.order_by(CallQueue.number).all()


def get_call_queue_by_number(db: Session, number: str) -> CallQueue | None:
    number = clean_queue_number(number)
    if not number:
        return None
    return (
        db.query(CallQueue)
        .filter(CallQueue.number == number, CallQueue.active.is_(True))
        .first()
    )


def user_call_queue(user: Employee | None) -> CallQueue | None:
    """صف تماس کارمند بر اساس گروه کاربری او."""
    if user is None or user.group is None:
        return None
    return user.group.call_queue


def user_can_see_queue(user: Employee, call: PhoneCall) -> bool:
    """مدیر سامانه همهٔ صف‌ها را می‌بیند؛ کارمند فقط صف گروه خودش را."""
    if user.role == "admin":
        return True
    queue = user_call_queue(user)
    if queue is None or not queue.active:
        return False
    return call.call_queue_id == queue.id


def user_can_handle_call(user: Employee, call: PhoneCall) -> bool:
    if user.role == "admin":
        return True
    if call.employee_id == user.id:
        return True
    return call.status == "ringing" and user_can_see_queue(user, call)


# ---------------------------------------------------------------------------
# دریافت تماس از ایزابل و پاپ‌آپ
# ---------------------------------------------------------------------------
def receive_incoming_call(
    db: Session, caller: str, queue_number: str = "", external_id: str = ""
) -> PhoneCall:
    """ثبت تماس ورودی از وب‌سرویس ایزابل و تطبیق شماره با مشتریان."""
    raw = str(caller or "").strip()
    number = normalize_phone(raw)
    if not number:
        raise ValueError("شماره تماس‌گیرنده (caller) الزامی است.")
    external = str(external_id or "").strip()[:120]
    if external:
        existing = (
            db.query(PhoneCall)
            .filter(
                PhoneCall.external_id == external,
                PhoneCall.source == "issabel",
            )
            .first()
        )
        if existing is not None:
            return existing
    number_queue = clean_queue_number(queue_number)[:40]
    queue = get_call_queue_by_number(db, number_queue) if number_queue else None
    service = find_service_by_contact_phone(db, raw)
    customer = service.customer if service is not None else find_customer_by_phone(db, number)
    call = PhoneCall(
        caller_number=number[:64],
        raw_caller=raw[:120],
        queue_number=number_queue,
        call_queue_id=queue.id if queue else None,
        source="issabel",
        external_id=external,
        customer_id=customer.id if customer else None,
        service_id=service.id if service else None,
        status="ringing",
    )
    db.add(call)
    db.commit()
    db.refresh(call)
    return call


def pending_calls(db: Session, user: Employee) -> list[PhoneCall]:
    """تماس‌های در انتظار پاسخ که باید برای این کاربر پاپ‌آپ شوند."""
    timeout = max(30, int(settings.call_ring_timeout_seconds or 300))
    cutoff = utcnow() - dt.timedelta(seconds=timeout)
    query = db.query(PhoneCall).filter(
        PhoneCall.status == "ringing",
        PhoneCall.created_at >= cutoff,
    )
    if user.role != "admin":
        queue = user_call_queue(user)
        if queue is None or not queue.active:
            return []
        query = query.filter(PhoneCall.call_queue_id == queue.id)
    return query.order_by(PhoneCall.id.desc()).limit(10).all()


def receive_call(db: Session, call: PhoneCall, employee: Employee) -> PhoneCall:
    """پاسخ دادن به تماس: تماس به این کارمند وصل و وارد صفحهٔ ثبت تماس می‌شود."""
    if call.status == "answered" and call.employee_id == employee.id:
        return call
    if call.status == "answered":
        raise ValueError("این تماس قبلاً توسط کارمند دیگری پاسخ داده شده است.")
    if call.status != "ringing":
        raise ValueError("این تماس در وضعیت قابل پاسخ نیست.")
    if not user_can_see_queue(employee, call):
        raise ValueError("این تماس مربوط به صف تماس شما نیست.")
    call.status = "answered"
    call.employee_id = employee.id
    call.answered_at = utcnow()
    call.updated_at = utcnow()
    db.commit()
    db.refresh(call)
    return call


# ---------------------------------------------------------------------------
# ثبت تماس، انتخاب مشتری و درخواست پشتیبانی
# ---------------------------------------------------------------------------
def _ensure_open(call: PhoneCall) -> None:
    if call.status == "ringing":
        raise ValueError("ابتدا تماس را دریافت کنید.")
    if call.status != "answered":
        raise ValueError("این تماس خاتمه یافته و قابل تغییر نیست.")


def assign_customer(db: Session, call: PhoneCall, customer_id: int | None) -> PhoneCall:
    """انتخاب یا تغییر مشتری تماس (برای تماس‌های با شماره ناشناس)."""
    _ensure_open(call)
    if customer_id:
        customer = db.get(Customer, int(customer_id))
        if customer is None:
            raise ValueError("مشتری انتخاب‌شده معتبر نیست.")
        call.customer_id = customer.id
        if call.service_id and call.service is not None:
            if call.service.customer_id != customer.id:
                call.service_id = None
    else:
        call.customer_id = None
        call.service_id = None
    call.updated_at = utcnow()
    db.commit()
    db.refresh(call)
    return call


def _validate_service(db: Session, call: PhoneCall, service_id: int) -> Service:
    service = db.get(Service, int(service_id)) if service_id else None
    if service is None:
        raise ValueError("سرویس انتخاب‌شده معتبر نیست.")
    if call.customer_id and service.customer_id != call.customer_id:
        raise ValueError("سرویس انتخاب‌شده متعلق به مشتری این تماس نیست.")
    return service


async def create_support_for_call(
    db: Session,
    call: PhoneCall,
    service_id: int,
    summary: str,
    employee: Employee,
) -> SupportTicket:
    """ثبت درخواست پشتیبانی برای سرویس انتخاب‌شده و بررسی مانیتورینگ آن."""
    _ensure_open(call)
    if call.support_ticket_id:
        raise ValueError("برای این تماس قبلاً درخواست پشتیبانی ثبت شده است.")
    if not service_id:
        raise ValueError("برای ثبت درخواست پشتیبانی، سرویس مشتری را انتخاب کنید.")
    service = _validate_service(db, call, service_id)
    summary = (summary or "").strip()
    if not summary:
        raise ValueError("خلاصهٔ مکالمه / توضیح تماس الزامی است.")
    from . import support_cases

    subject = f"تماس تلفنی — سرویس {service.code}"
    ticket = await support_cases.open_ticket(db, service, employee, subject, summary)
    call.customer_id = service.customer_id
    call.service_id = service.id
    call.summary = summary
    call.support_ticket_id = ticket.id
    call.updated_at = utcnow()
    db.commit()
    db.refresh(call)
    return ticket


def finish_call(
    db: Session,
    call: PhoneCall,
    service_id: int | None,
    summary: str,
) -> PhoneCall:
    """ثبت خلاصهٔ مکالمه و خاتمه تماس (با یا بدون درخواست پشتیبانی)."""
    _ensure_open(call)
    summary = (summary or "").strip()
    if not summary:
        raise ValueError("خلاصهٔ مکالمه / توضیح تماس الزامی است.")
    if call.support_ticket_id and call.support_ticket is not None:
        # سرویس تماسِ دارای درخواست پشتیبانی همان سرویس درخواست است.
        call.service_id = call.support_ticket.service_id
    elif service_id:
        service = _validate_service(db, call, service_id)
        if not call.customer_id:
            call.customer_id = service.customer_id
        call.service_id = service.id
    call.summary = summary
    call.status = "completed"
    call.completed_at = utcnow()
    call.updated_at = utcnow()
    db.commit()
    db.refresh(call)
    return call


def resolve_call(
    db: Session,
    call: PhoneCall,
    result: str,
    actions: str,
    summary: str,
    status: str,
    employee: Employee,
) -> PhoneCall:
    """ثبت نتیجه و اقدامات درخواست پشتیبانی همین تماس و خاتمه تماس."""
    _ensure_open(call)
    ticket = call.support_ticket
    if call.support_ticket_id is None or ticket is None:
        raise ValueError("برای این تماس درخواست پشتیبانی ثبت نشده است.")
    result = (result or "").strip()
    actions = (actions or "").strip()
    summary = (summary or "").strip()
    if not result and not actions:
        raise ValueError("نتیجه یا اقدامات انجام‌شده را وارد کنید.")
    if not summary:
        raise ValueError("خلاصهٔ مکالمه الزامی است.")
    from . import support_cases

    support_cases.record_resolution(
        db, ticket, result, actions, status or "resolved", employee=employee
    )
    call.service_id = ticket.service_id
    call.summary = summary
    call.status = "completed"
    call.completed_at = utcnow()
    call.updated_at = utcnow()
    db.commit()
    db.refresh(call)
    return call


def create_manual_call(
    db: Session,
    employee: Employee,
    caller: str,
    customer_id: int | None,
    service_id: int | None,
    summary: str,
) -> PhoneCall:
    """ثبت دستی تماس از صفحهٔ پروفایل: فقط تماس و خلاصهٔ مکالمه، بدون درخواست پشتیبانی."""
    summary = (summary or "").strip()
    if not summary:
        raise ValueError("خلاصهٔ مکالمه الزامی است.")
    raw = str(caller or "").strip()
    number = normalize_phone(raw)
    customer = None
    if customer_id:
        customer = db.get(Customer, int(customer_id))
        if customer is None:
            raise ValueError("مشتری انتخاب‌شده معتبر نیست.")
    elif number:
        customer = find_customer_by_phone(db, number)
    service = None
    if service_id:
        service = db.get(Service, int(service_id))
        if service is None:
            raise ValueError("سرویس انتخاب‌شده معتبر نیست.")
        if customer is not None and service.customer_id != customer.id:
            raise ValueError("سرویس انتخاب‌شده متعلق به مشتری انتخاب‌شده نیست.")
        if customer is None:
            customer = service.customer
    elif number:
        # شماره تماس‌گیرنده با شماره رابط یک سرویس یکسان است؛ همان سرویس پیش‌فرض می‌شود.
        matched = find_service_by_contact_phone(db, number)
        if matched is not None and (
            customer is None or matched.customer_id == customer.id
        ):
            service = matched
            if customer is None:
                customer = service.customer
    queue = user_call_queue(employee)
    now = utcnow()
    call = PhoneCall(
        caller_number=number[:64],
        raw_caller=raw[:120],
        queue_number=queue.number if queue else "",
        call_queue_id=queue.id if queue else None,
        source="manual",
        customer_id=customer.id if customer else None,
        service_id=service.id if service else None,
        employee_id=employee.id,
        status="completed",
        summary=summary,
        answered_at=now,
        completed_at=now,
    )
    db.add(call)
    db.commit()
    db.refresh(call)
    return call


def look_up_caller(db: Session, raw) -> tuple[Customer | None, Service | None]:
    """تطبیق شماره تماس‌گیرنده با رابط سرویس و سپس مشتری (برای پیش‌انتخاب در فرم)."""
    service = find_service_by_contact_phone(db, raw)
    customer = service.customer if service is not None else find_customer_by_phone(db, raw)
    return customer, service


def visible_calls_query(db: Session, user: Employee):
    """کارمند تماس‌های پاسخ‌داده‌شدهٔ خودش را می‌بیند؛ مدیر سامانه همه را."""
    query = db.query(PhoneCall)
    if user.role != "admin":
        query = query.filter(PhoneCall.employee_id == user.id)
    return query


# ---------------------------------------------------------------------------
# مدیریت صف‌های تماس (مدیر سامانه)
# ---------------------------------------------------------------------------
def _clean_queue_name(db: Session, name: str, exclude_id: int | None = None) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("نام صف تماس الزامی است.")
    query = db.query(CallQueue).filter(CallQueue.name == name)
    if exclude_id is not None:
        query = query.filter(CallQueue.id != exclude_id)
    if query.first():
        raise ValueError("صف تماسی با این نام قبلاً ثبت شده است.")
    return name


def _clean_queue_number(db: Session, number: str, exclude_id: int | None = None) -> str:
    number = clean_queue_number(number)
    if not number:
        raise ValueError("شماره صف تماس الزامی است.")
    query = db.query(CallQueue).filter(CallQueue.number == number)
    if exclude_id is not None:
        query = query.filter(CallQueue.id != exclude_id)
    if query.first():
        raise ValueError("این شماره صف قبلاً برای صف دیگری ثبت شده است.")
    return number


def create_call_queue(
    db: Session, name: str, number: str, description: str = ""
) -> CallQueue:
    queue = CallQueue(
        name=_clean_queue_name(db, name),
        number=_clean_queue_number(db, number),
        description=(description or "").strip(),
        active=True,
    )
    db.add(queue)
    db.commit()
    db.refresh(queue)
    return queue


def update_call_queue(
    db: Session,
    queue: CallQueue,
    name: str,
    number: str,
    description: str,
    active: bool,
) -> CallQueue:
    queue.name = _clean_queue_name(db, name, exclude_id=queue.id)
    queue.number = _clean_queue_number(db, number, exclude_id=queue.id)
    queue.description = (description or "").strip()
    queue.active = bool(active)
    queue.updated_at = utcnow()
    db.commit()
    db.refresh(queue)
    return queue


def delete_call_queue(db: Session, queue: CallQueue) -> None:
    if db.query(PhoneCall).filter(PhoneCall.call_queue_id == queue.id).first():
        raise ValueError(
            "برای این صف تماس ثبت شده و قابل حذف نیست؛ می‌توانید آن را غیرفعال کنید."
        )
    if db.query(UserGroup).filter(UserGroup.call_queue_id == queue.id).first():
        raise ValueError(
            "این صف به یک یا چند گروه کاربری اختصاص دارد؛ ابتدا از گروه‌ها بردارید."
        )
    db.delete(queue)
    db.commit()
