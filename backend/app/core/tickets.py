"""تیکت‌های مشتری: صف‌ها، وضعیت‌ها، نظرها و ورک‌فلو."""
from __future__ import annotations

import datetime as dt
import uuid
from pathlib import Path

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    Customer,
    Employee,
    Service,
    Ticket,
    TicketAttachment,
    TicketComment,
    TicketEvent,
    TicketQueue,
    TicketStatus,
    utcnow,
)

MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024  # حداکثر ۱۰ مگابایت برای هر فایل

STATUS_COLORS = {
    "gray": "خاکستری",
    "blue": "آبی",
    "green": "سبز",
    "orange": "نارنجی",
    "red": "قرمز",
    "purple": "بنفش",
}

DEFAULT_STATUSES = [
    ("باز", "blue", False),
    ("در حال بررسی", "orange", False),
    ("پاسخ داده شده", "green", False),
    ("بسته شده", "gray", True),
]

EVENT_TITLES = {
    "created": "ایجاد تیکت",
    "comment": "نظر",
    "queue": "تغییر صف",
    "status": "تغییر وضعیت",
}


def upload_root() -> Path:
    return Path(settings.upload_dir)


def save_attachment_bytes(
    data: bytes, filename: str, content_type: str = ""
) -> dict:
    """ذخیرهٔ فایل ضمیمه روی دیسک با نام یکتا و برگرداندن اطلاعات آن."""
    root = upload_root()
    root.mkdir(parents=True, exist_ok=True)
    name = Path((filename or "file").replace("\\", "/")).name.strip() or "file"
    if len(name) > 200:
        name = name[-200:]
    ext = Path(name).suffix
    if not ext or len(ext) > 12 or not all(ch.isalnum() or ch == "." for ch in ext):
        ext = ""
    stored = uuid.uuid4().hex + ext
    (root / stored).write_bytes(data)
    return {
        "filename": name,
        "stored_name": stored,
        "content_type": (content_type or "").strip()[:150],
        "size": len(data),
    }


def attachment_file_path(attachment: TicketAttachment) -> Path:
    return upload_root() / attachment.stored_name


def _ts(value: dt.datetime | None) -> dt.datetime:
    if value is None:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value


def employee_name(employee: Employee | None) -> str:
    if employee is None:
        return "سامانه"
    return employee.full_name or employee.username or "سامانه"


# ---------------------------------------------------------------------------
# مقادیر پیش‌فرض
# ---------------------------------------------------------------------------
def ensure_defaults(db: Session) -> None:
    """ساخت وضعیت‌های پیش‌فرض و صف اولیه در اولین اجرا."""
    if db.query(TicketStatus).count() == 0:
        for index, (name, color, is_closed) in enumerate(DEFAULT_STATUSES):
            db.add(
                TicketStatus(
                    name=name,
                    color=color,
                    is_closed=is_closed,
                    sort_order=index,
                )
            )
        db.commit()
    if db.query(TicketQueue).count() == 0:
        queue = TicketQueue(
            name="پشتیبانی",
            description="صف پیش‌فرض پشتیبانی",
            active=True,
        )
        queue.members = (
            db.query(Employee)
            .filter(Employee.active.is_(True), Employee.role != "admin")
            .all()
        )
        db.add(queue)
        db.commit()


# ---------------------------------------------------------------------------
# دسترسی و صف‌ها
# ---------------------------------------------------------------------------
def statuses(db: Session) -> list[TicketStatus]:
    return db.query(TicketStatus).order_by(TicketStatus.sort_order, TicketStatus.id).all()


def default_status(db: Session) -> TicketStatus | None:
    rows = statuses(db)
    for row in rows:
        if not row.is_closed:
            return row
    return rows[0] if rows else None


def all_queues(db: Session, active_only: bool = False) -> list[TicketQueue]:
    """همهٔ صف‌های سامانه (برای مقصد انتقال تیکت)."""
    query = db.query(TicketQueue)
    if active_only:
        query = query.filter(TicketQueue.active.is_(True))
    return query.order_by(TicketQueue.id).all()


def accessible_queues(
    db: Session, user: Employee, active_only: bool = False
) -> list[TicketQueue]:
    if user.role == "admin":
        return all_queues(db, active_only=active_only)
    query = db.query(TicketQueue).filter(
        TicketQueue.members.any(Employee.id == user.id)
    )
    if active_only:
        query = query.filter(TicketQueue.active.is_(True))
    return query.order_by(TicketQueue.id).all()


def can_access_ticket(db: Session, ticket: Ticket, user: Employee) -> bool:
    if user.role == "admin":
        return True
    if ticket.created_by == user.id:
        return True
    queue_ids = {queue.id for queue in accessible_queues(db, user)}
    return ticket.queue_id in queue_ids


def visible_tickets_query(db: Session, user: Employee):
    query = db.query(Ticket)
    if user.role == "admin":
        return query
    queue_ids = [queue.id for queue in accessible_queues(db, user)]
    condition = Ticket.created_by == user.id
    if queue_ids:
        condition = or_(condition, Ticket.queue_id.in_(queue_ids))
    return query.filter(condition)


def customer_tickets(db: Session, customer_id: int, user: Employee) -> list[Ticket]:
    return (
        visible_tickets_query(db, user)
        .filter(Ticket.customer_id == customer_id)
        .order_by(Ticket.id.desc())
        .all()
    )


# ---------------------------------------------------------------------------
# عملیات تیکت
# ---------------------------------------------------------------------------
def create_ticket(
    db: Session,
    customer: Customer,
    queue: TicketQueue,
    status: TicketStatus,
    creator: Employee,
    subject: str,
    description: str,
    service_id: int = 0,
    attachments: list[dict] | None = None,
) -> Ticket:
    subject = (subject or "").strip()
    if not subject:
        raise ValueError("موضوع تیکت الزامی است")
    service = None
    if service_id:
        service = db.get(Service, service_id)
        if service is None or service.customer_id != customer.id:
            raise ValueError("سرویس انتخاب‌شده متعلق به این مشتری نیست")
    ticket = Ticket(
        customer_id=customer.id,
        service_id=service.id if service else None,
        queue_id=queue.id,
        status_id=status.id,
        created_by=creator.id,
        subject=subject,
        description=(description or "").strip(),
    )
    db.add(ticket)
    db.flush()
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            employee_id=creator.id,
            action="created",
            to_queue=queue.name,
            to_status=status.name,
        )
    )
    for item in attachments or []:
        db.add(
            TicketAttachment(
                ticket_id=ticket.id,
                comment_id=None,
                employee_id=creator.id,
                **item,
            )
        )
    db.commit()
    db.refresh(ticket)
    return ticket


def add_comment(
    db: Session,
    ticket: Ticket,
    employee: Employee,
    body: str,
    attachments: list[dict] | None = None,
) -> TicketComment:
    body = (body or "").strip()
    attachments = attachments or []
    if not body and not attachments:
        raise ValueError("متن نظر الزامی است")
    comment = TicketComment(ticket_id=ticket.id, employee_id=employee.id, body=body)
    db.add(comment)
    db.flush()
    for item in attachments:
        db.add(
            TicketAttachment(
                ticket_id=ticket.id,
                comment_id=comment.id,
                employee_id=employee.id,
                **item,
            )
        )
    ticket.updated_at = utcnow()
    db.commit()
    db.refresh(comment)
    return comment


def move_queue(
    db: Session, ticket: Ticket, employee: Employee, queue: TicketQueue
) -> Ticket:
    if ticket.queue_id == queue.id:
        raise ValueError("تیکت هم‌اکنون در همین صف است")
    if not queue.active:
        raise ValueError("صف انتخاب‌شده غیرفعال است.")
    old_name = ticket.queue.name if ticket.queue else ""
    ticket.queue_id = queue.id
    ticket.updated_at = utcnow()
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            employee_id=employee.id,
            action="queue",
            from_queue=old_name,
            to_queue=queue.name,
        )
    )
    db.commit()
    db.refresh(ticket)
    return ticket


def change_status(
    db: Session, ticket: Ticket, employee: Employee, status: TicketStatus
) -> Ticket:
    if ticket.status_id == status.id:
        raise ValueError("وضعیت تیکت هم‌اکنون همین است")
    old_name = ticket.status.name if ticket.status else ""
    ticket.status_id = status.id
    ticket.updated_at = utcnow()
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            employee_id=employee.id,
            action="status",
            from_status=old_name,
            to_status=status.name,
        )
    )
    db.commit()
    db.refresh(ticket)
    return ticket


def timeline(ticket: Ticket) -> list[dict]:
    """ورک‌فلو تیکت: رویدادها و نظرها به ترتیب زمان (هر نظر فقط یک بار)."""
    items: list[dict] = []
    for event in ticket.events:
        if event.action == "comment":
            # نظرها از جدول نظرات نمایش داده می‌شوند تا تکراری نباشند.
            continue
        detail = ""
        if event.action == "created":
            detail = f"صف: {event.to_queue} · وضعیت: {event.to_status}"
        elif event.action == "queue":
            detail = f"از «{event.from_queue or '—'}» به «{event.to_queue or '—'}»"
        elif event.action == "status":
            detail = f"از «{event.from_status or '—'}» به «{event.to_status or '—'}»"
        items.append(
            {
                "kind": event.action,
                "title": EVENT_TITLES.get(event.action, event.action),
                "detail": detail,
                "actor": employee_name(event.employee),
                "created_at": event.created_at,
                "order": event.id * 10,
            }
        )
    if (ticket.description or "").strip():
        items.append(
            {
                "kind": "comment",
                "title": "نظر",
                "detail": ticket.description,
                "actor": employee_name(ticket.creator),
                "created_at": ticket.created_at,
                "order": -1,
            }
        )
    for comment in ticket.comments:
        items.append(
            {
                "kind": "comment",
                "title": "نظر",
                "detail": comment.body,
                "actor": employee_name(comment.employee),
                "created_at": comment.created_at,
                "order": comment.id * 10 + 1,
            }
        )
    items.sort(key=lambda item: (_ts(item["created_at"]), item["order"]))
    return items


# ---------------------------------------------------------------------------
# مدیریت صف‌ها (مدیر سامانه)
# ---------------------------------------------------------------------------
def _queue_name(db: Session, name: str, exclude_id: int | None = None) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("نام صف الزامی است")
    query = db.query(TicketQueue).filter(TicketQueue.name == name)
    if exclude_id is not None:
        query = query.filter(TicketQueue.id != exclude_id)
    if query.first():
        raise ValueError("صفی با این نام قبلاً ثبت شده است")
    return name


def _members(db: Session, member_ids: list[int]) -> list[Employee]:
    clean_ids = sorted({int(value) for value in member_ids if int(value) > 0})
    if not clean_ids:
        return []
    return db.query(Employee).filter(Employee.id.in_(clean_ids)).all()


def create_queue(
    db: Session, name: str, description: str, member_ids: list[int]
) -> TicketQueue:
    queue = TicketQueue(
        name=_queue_name(db, name),
        description=(description or "").strip(),
        active=True,
    )
    queue.members = _members(db, member_ids)
    db.add(queue)
    db.commit()
    db.refresh(queue)
    return queue


def update_queue(
    db: Session,
    queue: TicketQueue,
    name: str,
    description: str,
    active: bool,
    member_ids: list[int],
) -> TicketQueue:
    queue.name = _queue_name(db, name, exclude_id=queue.id)
    queue.description = (description or "").strip()
    queue.active = active
    queue.members = _members(db, member_ids)
    db.commit()
    db.refresh(queue)
    return queue


def delete_queue(db: Session, queue: TicketQueue) -> None:
    if db.query(Ticket).filter(Ticket.queue_id == queue.id).first():
        raise ValueError("این صف تیکت دارد و قابل حذف نیست؛ می‌توانید آن را غیرفعال کنید")
    db.delete(queue)
    db.commit()


# ---------------------------------------------------------------------------
# مدیریت وضعیت‌ها (مدیر سامانه)
# ---------------------------------------------------------------------------
def _status_name(db: Session, name: str, exclude_id: int | None = None) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("نام وضعیت الزامی است")
    query = db.query(TicketStatus).filter(TicketStatus.name == name)
    if exclude_id is not None:
        query = query.filter(TicketStatus.id != exclude_id)
    if query.first():
        raise ValueError("وضعیتی با این نام قبلاً ثبت شده است")
    return name


def _status_color(color: str) -> str:
    color = (color or "gray").strip()
    return color if color in STATUS_COLORS else "gray"


def create_status(db: Session, name: str, color: str, is_closed: bool) -> TicketStatus:
    rows = statuses(db)
    next_order = (max((row.sort_order or 0) for row in rows) + 1) if rows else 0
    status = TicketStatus(
        name=_status_name(db, name),
        color=_status_color(color),
        is_closed=bool(is_closed),
        sort_order=next_order,
    )
    db.add(status)
    db.commit()
    db.refresh(status)
    return status


def update_status(
    db: Session, status: TicketStatus, name: str, color: str, is_closed: bool
) -> TicketStatus:
    status.name = _status_name(db, name, exclude_id=status.id)
    status.color = _status_color(color)
    status.is_closed = bool(is_closed)
    db.commit()
    db.refresh(status)
    return status


def delete_status(db: Session, status: TicketStatus) -> None:
    if db.query(Ticket).filter(Ticket.status_id == status.id).first():
        raise ValueError("این وضعیت برای تیکت‌ها استفاده شده و قابل حذف نیست")
    if db.query(TicketStatus).count() <= 1:
        raise ValueError("حداقل یک وضعیت باید در سامانه باقی بماند")
    db.delete(status)
    db.commit()
