"""فرایند پشتیبانی مبتنی بر سرویس.

برای یک سرویس ثبت‌شده درخواست پشتیبانی باز می‌شود، وضعیت دستگاه‌ها و سنسورهای
مانیتورینگ روی همهٔ IPهای ثبت‌شدهٔ همان سرویس (Station، رادیو AP و IPهای
استاتیک) از PRTG خوانده می‌شود، مدل هوش مصنوعی وضعیت را با توجه به تاریخچهٔ پشتیبانی تحلیل می‌کند و
همان لحظه در دیتابیس ذخیره می‌شود. نتیجهٔ نهایی و اقدامات انجام‌شده نیز پس از
بررسی توسط کارشناس ثبت و برای پشتیبانی‌های بعدی نگه داشته می‌شود.
"""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from ..integrations.ai import AIError, ai
from ..integrations.prtg import PRTGError, prtg
from .jalali import format_jalali
from ..models import (
    TICKET_STATUS_LABELS,
    Employee,
    Service,
    SupportCheck,
    SupportTicket,
    utcnow,
)

PRTG_STATUS_LABELS = {
    "1": "Unknown (ناشناخته)",
    "2": "Collecting (در حال جمع‌آوری)",
    "3": "Up (سالم)",
    "4": "Warning (هشدار)",
    "5": "Down (قطع)",
    "6": "No Probe (بدون پروب)",
    "7": "Paused (متوقف)",
}

SYSTEM_PROMPT = (
    "تو کارشناس ارشد پشتیبانی شبکهٔ رادیویی و مانیتورینگ PRTG هستی. "
    "فقط بر پایهٔ دادهٔ مانیتورینگ، اطلاعات سرویس و تاریخچهٔ پشتیبانی که به تو داده "
    "می‌شود تحلیل کن و چیزی از خودت نساز. قواعد مهم تحلیل: "
    "۱) ابتدا علت را از سلسله‌مراتب شبکه استنباط کن؛ اگر رادیو مشتری (Station) و "
    "رادیو AP هر دو Down باشند، علت را قطعی پاپ سایت یا لینک بالادست اعلام کن، نه "
    "قطعی آنتن/رادیوی AP؛ چون با قطع پاپ سایت، AP هم قطع نمایش داده می‌شود. "
    "۲) اگر فقط رادیو مشتری قطع و AP سالم باشد، مشکل را سمت مشتری (آنتن، رادیو، برق "
    "یا تنظیمات) بدان. ۳) اگر AP قطع و رادیو مشتری سالم باشد، احتمال مشکل خود AP، "
    "پورت یا برق آن را مطرح کن. ۴) اگر برای IPها سنسوری پیدا نشده، آن را کمبود داده و "
    "نیاز به بررسی ثبت IPها اعلام کن و تشخیص قطعی نده. "
    "از تاریخچهٔ پشتیبانی و اقدامات قبلی برای پیشنهاد رفع مشکل استفاده کن. "
    "پاسخ را فارسی، ساختاریافته و کوتاه با این بخش‌ها بده: «وضعیت فعلی»، «علت احتمالی»، "
    "«پیشنهاد اقدام»، «اولویت». در پایان یک جملهٔ کوتاه مناسب اطلاع‌رسانی به مشتری بنویس."
)


# ---------------------------------------------------------------------------
# اهداف بررسی (IPهای ثبت‌شده)
# ---------------------------------------------------------------------------
def service_targets(service: Service) -> list[dict]:
    """IPهای ثبت‌شده روی همین سرویس: رادیو مشتری، رادیو AP و IPهای استاتیک."""
    targets: list[dict] = []
    seen: set[str] = set()

    def add(role: str, label: str, ip: str, source: str = "سرویس") -> None:
        ip = (ip or "").strip()
        if not ip or ip in seen:
            return
        seen.add(ip)
        targets.append({"role": role, "label": label, "ip": ip, "source": source})

    add("station", "رادیو مشتری (Station)", service.station_ip)
    add("ap", "رادیو AP", service.ap_ip)
    for row in service.static_ips:
        add("static", "IP استاتیک سرویس", row.ip, "IP استاتیک")
    return targets


def _status_label(value) -> str:
    code = str(value if value is not None else "").strip()
    if not code:
        return "نامشخص"
    return PRTG_STATUS_LABELS.get(code, f"نامشخص ({code})")


def _normalize_sensor(row: dict) -> dict:
    code = str(row.get("status", row.get("status_raw", "")) or "").strip()
    return {
        "id": str(row.get("objid", "") or ""),
        "name": str(row.get("sensor", row.get("name", "")) or ""),
        "device": str(row.get("device", "") or ""),
        "host": str(row.get("host", "") or ""),
        "status_code": code,
        "status": _status_label(code),
        "lastvalue": str(row.get("lastvalue", "") or ""),
        "message": str(row.get("message", "") or ""),
    }


async def collect_snapshot(service: Service) -> dict:
    """خواندن وضعیت سنسورهای همهٔ IPهای سرویس از PRTG."""
    snapshot: dict = {
        "fetched_at": utcnow().isoformat(timespec="seconds"),
        "prtg_configured": prtg.configured,
        "targets": [],
        "errors": [],
    }
    if not prtg.configured:
        snapshot["errors"].append(
            "اتصال PRTG پیکربندی نشده است؛ وضعیت از مانیتورینگ خوانده نشد."
        )

    for target in service_targets(service):
        sensors: list[dict] = []
        if prtg.configured:
            try:
                rows = await prtg.sensors_for_ip(target["ip"])
            except PRTGError as exc:
                rows = []
                snapshot["errors"].append(f"{target['label']} ({target['ip']}): {exc}")
            sensors = [_normalize_sensor(row) for row in rows]
        devices = sorted({row["device"] for row in sensors if row["device"]})
        down = sum(1 for row in sensors if row["status_code"] == "5")
        warning = sum(1 for row in sensors if row["status_code"] == "4")
        snapshot["targets"].append(
            {
                **target,
                "sensors": sensors,
                "devices": devices,
                "device_count": len(devices),
                "sensor_count": len(sensors),
                "down": down,
                "warning": warning,
            }
        )

    snapshot["totals"] = {
        "targets": len(snapshot["targets"]),
        "devices": sum(t["device_count"] for t in snapshot["targets"]),
        "sensors": sum(t["sensor_count"] for t in snapshot["targets"]),
        "down": sum(t["down"] for t in snapshot["targets"]),
        "warning": sum(t["warning"] for t in snapshot["targets"]),
    }
    return snapshot


# ---------------------------------------------------------------------------
# تحلیل قاعده‌محور (پشتیبان زمانی که مدل در دسترس نیست)
# ---------------------------------------------------------------------------
def _target_state(target: dict) -> str:
    if not target["sensors"]:
        return "بدون سنسور"
    if target["down"]:
        return "قطع"
    if target["warning"]:
        return "هشدار"
    return "سالم"


def rule_analysis(service: Service, snapshot: dict) -> str:
    targets = snapshot.get("targets") or []
    by_role = {target["role"]: target for target in targets}
    station = by_role.get("station")
    ap = by_role.get("ap") or by_role.get("pop_ap")
    pop_targets = [t for t in targets if str(t["role"]).startswith("pop")]

    lines = [f"تحلیل خودکار وضعیت سرویس {service.code}:", ""]
    for target in targets:
        detail = (
            f" — {target['down']} قطع، {target['warning']} هشدار از {target['sensor_count']} سنسور"
            if target["sensors"]
            else " — سنسوری در مانیتورینگ یافت نشد"
        )
        lines.append(
            f"- {target['label']} ({target['ip']}): {_target_state(target)}{detail}"
        )

    station_down = bool(station and station["down"])
    ap_down = bool(ap and ap["down"])
    station_ok = bool(station and station["sensors"] and not station["down"])
    ap_ok = bool(ap and ap["sensors"] and not ap["down"])
    pop_down = any(target["down"] for target in pop_targets)

    lines.append("")
    if station_down and ap_down:
        lines.append(
            "نتیجه: هم‌زمانی قطعی رادیو مشتری و رادیو AP نشان می‌دهد قطعی از سمت پاپ سایت "
            "یا لینک بالادست است، نه آنتن/رادیوی AP مشتری؛ زیرا با قطع پاپ سایت، AP نیز "
            "قطع نمایش داده می‌شود."
        )
    elif station_down:
        lines.append(
            "نتیجه: فقط رادیو مشتری قطع است و رادیو AP سالم است؛ احتمال مشکل در آنتن، "
            "رادیو، برق یا تنظیمات سمت مشتری بیشتر است و سمت پاپ سایت سالم به نظر می‌رسد."
        )
    elif ap_down:
        lines.append(
            "نتیجه: رادیو مشتری سالم است ولی رادیو AP قطع است؛ احتمال مشکل در خود AP، "
            "پورت یا برق آن وجود دارد (نه آنتن مشتری)."
        )
    elif pop_down:
        lines.append(
            "نتیجه: یکی از تجهیزات پاپ سایت قطع است؛ ابتدا وضعیت پاپ سایت و لینک بالادست "
            "بررسی شود."
        )
    elif station_ok and ap_ok:
        lines.append(
            "نتیجه: اتصال رادیویی مشتری و AP سالم است؛ اگر مشتری قطعی دارد، احتمال مشکل "
            "در شبکه/تجهیزات داخلی سمت مشتری یا تنظیمات IP است."
        )
    elif not any(target["sensors"] for target in targets):
        lines.append(
            "نتیجه: برای IPهای ثبت‌شده سنسوری در مانیتورینگ پیدا نشد؛ ابتدا صحت IPها و "
            "نام‌گذاری دستگاه در PRTG بررسی شود."
        )
    else:
        lines.append(
            "نتیجه: وضعیت قطعی مشخصی در سنسورها دیده نمی‌شود؛ برای تشخیص دقیق‌تر، وضعیت "
            "را با تاریخچهٔ پشتیبانی و بازدید میدانی تطبیق دهید."
        )

    if snapshot.get("errors"):
        lines.append("")
        lines.append("هشدارهای جمع‌آوری داده:")
        lines.extend(f"- {error}" for error in snapshot["errors"])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# تاریخچه و تحلیل مدل
# ---------------------------------------------------------------------------
def previous_tickets(
    db: Session, service_id: int, exclude_id: int | None = None, limit: int = 10
) -> list[SupportTicket]:
    query = db.query(SupportTicket).filter(SupportTicket.service_id == service_id)
    if exclude_id is not None:
        query = query.filter(SupportTicket.id != exclude_id)
    return query.order_by(SupportTicket.id.desc()).limit(limit).all()


def customer_tickets(
    db: Session, customer_id: int, limit: int = 100
) -> list[SupportTicket]:
    """درخواست‌های پشتیبانی همهٔ سرویس‌های یک مشتری."""
    return (
        db.query(SupportTicket)
        .join(Service, SupportTicket.service_id == Service.id)
        .filter(Service.customer_id == customer_id)
        .order_by(SupportTicket.id.desc())
        .limit(limit)
        .all()
    )


def _history_payload(rows: list[SupportTicket]) -> list[dict]:
    return [
        {
            "created_at": format_jalali(row.created_at, with_time=True)
            if row.created_at
            else "",
            "subject": row.subject,
            "description": row.description,
            "status": TICKET_STATUS_LABELS.get(row.status, row.status),
            "result": row.result,
            "actions_taken": row.actions_taken,
        }
        for row in rows
    ]


def _ai_snapshot(snapshot: dict) -> dict:
    return {
        "fetched_at": format_jalali(snapshot.get("fetched_at", ""), with_time=True)
        if snapshot.get("fetched_at")
        else "",
        "totals": snapshot.get("totals", {}),
        "errors": snapshot.get("errors", []),
        "targets": [
            {
                "role": target["role"],
                "label": target["label"],
                "ip": target["ip"],
                "sensor_count": target["sensor_count"],
                "down": target["down"],
                "warning": target["warning"],
                "sensors": target["sensors"][:30],
            }
            for target in snapshot.get("targets", [])
        ],
    }


async def analyze(
    db: Session, service: Service, snapshot: dict, exclude_id: int | None = None
) -> tuple[str, str]:
    """تحلیل وضعیت با مدل؛ در نبود مدل تحلیل قاعده‌محور برمی‌گردد."""
    fallback = rule_analysis(service, snapshot)
    if not ai.configured:
        return fallback, "مدل هوش مصنوعی پیکربندی نشده است؛ تحلیل قاعده‌محور ذخیره شد."

    payload = {
        "service": {
            "code": service.code,
            "customer": service.customer.display_name if service.customer else "",
            "pop_site": service.pop_site.name if service.pop_site else "",
            "service_type": service.service_type,
            "medium": service.medium,
            "bandwidth_mbps": service.bandwidth_mbps,
            "station_ip": service.station_ip or "",
            "ap_ip": service.ap_ip or "",
            "radio_model": service.radio_model,
            "address": service.address,
        },
        "monitoring": _ai_snapshot(snapshot),
        "previous_support": _history_payload(
            previous_tickets(db, service.id, exclude_id=exclude_id)
        ),
    }
    prompt = (
        "اطلاعات سرویس، وضعیت فعلی سنسورهای مانیتورینگ و تاریخچهٔ پشتیبانی این "
        "سرویس را در ادامه می‌بینی. وضعیت فعلی مشتری را تحلیل کن و تشخیص بده "
        "مشکل از کدام بخش شبکه است؛ سپس با توجه به اقدامات قبلی، پیشنهاد رفع مشکل "
        "بده.\n\n" + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    try:
        text = await ai.chat([{"role": "user", "content": prompt}], system=SYSTEM_PROMPT)
    except AIError as exc:
        return fallback, f"مدل پاسخ نداد ({exc})؛ تحلیل قاعده‌محور ذخیره شد."
    if not text.strip():
        return fallback, "پاسخ مدل خالی بود؛ تحلیل قاعده‌محور ذخیره شد."
    return text.strip(), ""


# ---------------------------------------------------------------------------
# عملیات درخواست پشتیبانی
# ---------------------------------------------------------------------------
async def open_ticket(
    db: Session, service: Service, employee: Employee, subject: str, description: str
) -> SupportTicket:
    ticket = SupportTicket(
        service_id=service.id,
        customer_id=service.customer_id,
        employee_id=employee.id,
        subject=(subject or "").strip() or f"درخواست پشتیبانی سرویس {service.code}",
        description=(description or "").strip(),
        status="open",
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    await run_check(db, ticket, employee)
    return ticket


async def run_check(
    db: Session, ticket: SupportTicket, employee: Employee
) -> SupportCheck:
    service = db.get(Service, ticket.service_id)
    if service is None:
        raise ValueError("سرویس این درخواست پیدا نشد")
    snapshot = await collect_snapshot(service)
    analysis, note = await analyze(db, service, snapshot, exclude_id=ticket.id)
    if note:
        snapshot["errors"] = [*snapshot.get("errors", []), note]
    prtg_ok = bool(prtg.configured) and not any(
        error for error in snapshot.get("errors", []) if not error.startswith("مدل")
    )
    check = SupportCheck(
        ticket_id=ticket.id,
        employee_id=employee.id,
        prtg_ok=prtg_ok,
        analysis=analysis,
        snapshot=json.dumps(snapshot, ensure_ascii=False),
    )
    db.add(check)
    ticket.updated_at = utcnow()
    db.commit()
    db.refresh(check)
    return check


def load_snapshot(check: SupportCheck | None) -> dict:
    if check is None or not check.snapshot:
        return {}
    try:
        data = json.loads(check.snapshot)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record_resolution(
    db: Session, ticket: SupportTicket, result: str, actions: str, status: str
) -> SupportTicket:
    """ثبت نتیجه و اقدامات انجام‌شده برای استفاده در پشتیبانی‌های بعدی."""
    status = status if status in TICKET_STATUS_LABELS else "resolved"
    ticket.result = (result or "").strip()
    ticket.actions_taken = (actions or "").strip()
    ticket.status = status
    ticket.closed_at = utcnow() if status == "resolved" else None
    ticket.updated_at = utcnow()
    db.commit()
    db.refresh(ticket)
    return ticket
