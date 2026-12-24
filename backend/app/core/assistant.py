"""دستیار هوش مصنوعی — پاسخ بر پایهٔ دادهٔ مشتریان، سرویس‌ها و پاپ سایت‌ها."""
from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..integrations.ai import AIError, ai
from ..models import ChatMessage, Customer, Employee, PopSite, Service

SYSTEM_PROMPT = (
    "تو دستیار پشتیبانی سامانهٔ enova هستی. پاسخ‌ها را کوتاه، دقیق و فارسی بده. "
    "در پاسخ‌ها فقط بر پایهٔ خلاصهٔ داده‌ای که در اختیارت قرار می‌گیرد صحبت کن و "
    "اگر داده‌ای موجود نیست صریح بگو که در سامانه ثبت نشده است."
)

HISTORY_LIMIT = 12


def build_context(db: Session) -> str:
    customers_total = db.query(func.count(Customer.id)).scalar() or 0
    services_total = db.query(func.count(Service.id)).scalar() or 0
    pop_total = db.query(func.count(PopSite.id)).scalar() or 0
    bandwidth = db.query(func.coalesce(func.sum(Service.bandwidth_mbps), 0)).scalar() or 0

    pop_rows = (
        db.query(PopSite.name, PopSite.location, func.count(Service.id))
        .outerjoin(Service, Service.pop_site_id == PopSite.id)
        .group_by(PopSite.id, PopSite.name, PopSite.location)
        .order_by(PopSite.name)
        .limit(20)
        .all()
    )
    recent = (
        db.query(Service.code, Service.service_type, Service.station_ip)
        .order_by(Service.created_at.desc())
        .limit(10)
        .all()
    )

    lines = [
        f"تعداد مشتریان: {customers_total}",
        f"تعداد سرویس‌ها: {services_total}",
        f"تعداد پاپ سایت‌ها: {pop_total}",
        f"جمع پهنای باند (مگ): {int(bandwidth or 0)}",
        "پاپ سایت‌ها (نام | لوکیشن | تعداد سرویس):",
    ]
    lines += [
        f"- {name} | {location or '—'} | {count}" for name, location, count in pop_rows
    ] or ["- موردی ثبت نشده است"]
    lines.append("آخرین سرویس‌ها (کد | نوع | IP Station):")
    lines += [
        f"- {code} | {service_type or '—'} | {station_ip or '—'}"
        for code, service_type, station_ip in recent
    ] or ["- موردی ثبت نشده است"]
    return "\n".join(lines)


async def answer_text(db: Session, text: str) -> str:
    system = f"{SYSTEM_PROMPT}\n\nخلاصهٔ وضعیت سامانه:\n{build_context(db)}"
    try:
        return await ai.chat([{"role": "user", "content": text}], system=system)
    except AIError as exc:
        return f"پاسخ‌گویی مدل ممکن نیست: {exc}"


async def ask(db: Session, employee: Employee, text: str) -> ChatMessage:
    """پرسش کارمند در پنل؛ پرسش و پاسخ در جدول chat_messages ذخیره می‌شود."""
    text = (text or "").strip()
    if not text:
        raise ValueError("متن پرسش خالی است")
    db.add(ChatMessage(employee_id=employee.id, role="user", content=text))
    db.commit()

    history = (
        db.query(ChatMessage)
        .filter(ChatMessage.employee_id == employee.id)
        .order_by(ChatMessage.id.desc())
        .limit(HISTORY_LIMIT)
        .all()
    )
    history.reverse()
    message = await answer_text(db, text)
    reply = ChatMessage(employee_id=employee.id, role="assistant", content=message)
    db.add(reply)
    db.commit()
    db.refresh(reply)
    return reply


def history(db: Session, employee: Employee, limit: int = 50) -> list[ChatMessage]:
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.employee_id == employee.id)
        .order_by(ChatMessage.id.desc())
        .limit(limit)
        .all()
    )
    rows.reverse()
    return rows


async def reply_to_telegram(text: str) -> str:
    """پاسخ به پیام تلگرام با همان مدل و همان خلاصهٔ داده."""
    db = SessionLocal()
    try:
        return await answer_text(db, text)
    finally:
        db.close()
