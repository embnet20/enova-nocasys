"""منطق سرویس‌ها — کد یکتا، IP Station یکتا و IPهای استاتیک نامحدود."""
from __future__ import annotations

import ipaddress

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import Customer, PopSite, Service, ServiceContact, ServiceIP
from .jalali import normalize_date_input

SERVICE_FIELDS = [
    "code",
    "customer_id",
    "pop_site_id",
    "archive_no",
    "contract_physical",
    "medium",
    "service_type",
    "bandwidth_mbps",
    "ip_count",
    "start_date",
    "reseller",
    "station_ip",
    "ap_ip",
    "radio_model",
    "ap_owner",
    "station_owner",
    "address",
    "form_no",
]

_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def clean(value) -> str:
    return str(value or "").strip()


def normalize_digits(value) -> str:
    return clean(value).translate(_MAP)


def to_int(value, default: int = 0) -> int:
    text = normalize_digits(value).replace(",", "")
    try:
        return int(text)
    except (TypeError, ValueError):
        return default


def normalize_ip(value: str, label: str) -> str:
    text = normalize_digits(value)
    if not text:
        return ""
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        raise ValueError(f"{label} «{text}» یک آدرس IP معتبر نیست") from None


def parse_static_ips(text: str) -> list[str]:
    """چند IP از ورودی چندخطی/کاما جدا شده؛ بدون محدودیت تعداد."""
    result: list[str] = []
    for chunk in str(text or "").replace(",", "\n").replace(";", "\n").split():
        ip = normalize_ip(chunk, "IP استاتیک")
        if ip and ip not in result:
            result.append(ip)
    return result


def clean_contact_phone(value) -> str:
    """شماره تماس رابط را به شکل ساده (فقط ارقام لاتین و +) نگه می‌دارد."""
    text = normalize_digits(value)
    return "".join(ch for ch in text if ch.isdigit() or ch == "+")[:50]


def parse_contacts(pairs) -> list[tuple[str, str]]:
    """ردیف‌های رابط سرویس (نام، شماره)؛ ردیف‌های کاملاً خالی حذف می‌شوند."""
    result: list[tuple[str, str]] = []
    for item in pairs or []:
        if isinstance(item, dict):
            name = clean(item.get("name"))
            phone = item.get("phone")
        else:
            name = clean(item[0])
            phone = item[1]
        name = name[:150]
        phone = clean_contact_phone(phone)
        if not name and not phone:
            continue
        result.append((name, phone))
    return result


def set_contacts(service: Service, contacts: list[tuple[str, str]]) -> None:
    service.contacts.clear()
    for name, phone in contacts:
        service.contacts.append(ServiceContact(name=name, phone=phone))


def _ensure_unique_code(db: Session, code: str, exclude_id: int | None = None) -> str:
    code = clean(code)
    if not code:
        raise ValueError("کد سرویس الزامی است")
    query = db.query(Service).filter(Service.code == code)
    if exclude_id is not None:
        query = query.filter(Service.id != exclude_id)
    if query.first():
        raise ValueError("کد سرویس تکراری است")
    return code


def _ensure_station_ip(db: Session, value: str, exclude_id: int | None = None) -> str | None:
    station_ip = normalize_ip(value, "IP Station")
    if not station_ip:
        return None
    query = db.query(Service).filter(Service.station_ip == station_ip)
    if exclude_id is not None:
        query = query.filter(Service.id != exclude_id)
    if query.first():
        raise ValueError("IP Station تکراری است")
    return station_ip


def _apply(db: Session, service: Service, values: dict[str, str]) -> None:
    customer_id = to_int(values.get("customer_id"))
    customer = db.get(Customer, customer_id) if customer_id else None
    if customer is None:
        raise ValueError("انتخاب مشتری الزامی است")

    service.customer_id = customer.id

    pop_site_id = to_int(values.get("pop_site_id"))
    pop_site = db.get(PopSite, pop_site_id) if pop_site_id else None
    if pop_site_id and pop_site is None:
        raise ValueError("پاپ سایت انتخاب‌شده معتبر نیست")
    service.pop_site_id = pop_site.id if pop_site else None

    service.code = _ensure_unique_code(
        db, values.get("code", ""), exclude_id=service.id
    )
    service.archive_no = clean(values.get("archive_no"))
    service.contract_physical = clean(values.get("contract_physical"))
    service.medium = clean(values.get("medium"))
    service.service_type = clean(values.get("service_type"))
    service.bandwidth_mbps = max(0, to_int(values.get("bandwidth_mbps")))
    service.start_date = normalize_date_input(values.get("start_date"))
    service.reseller = clean(values.get("reseller"))
    service.station_ip = _ensure_station_ip(
        db, values.get("station_ip", ""), exclude_id=service.id
    )
    service.ap_ip = normalize_ip(values.get("ap_ip", ""), "IP AP")
    service.radio_model = clean(values.get("radio_model"))
    service.ap_owner = clean(values.get("ap_owner"))
    service.station_owner = clean(values.get("station_owner"))
    service.address = clean(values.get("address"))
    service.form_no = clean(values.get("form_no"))
    service.technical_approved = bool(values.get("technical_approved"))
    service.sales_approved = bool(values.get("sales_approved"))
    service.finance_approved = bool(values.get("finance_approved"))


def set_static_ips(service: Service, ips: list[str]) -> None:
    service.static_ips.clear()
    for ip in ips:
        service.static_ips.append(ServiceIP(ip=ip))


def create_service(
    db: Session,
    values: dict[str, str],
    static_ips_text: str = "",
    contacts=None,
) -> Service:
    service = Service()
    _apply(db, service, values)
    ips = parse_static_ips(static_ips_text)
    for ip in ips:
        service.static_ips.append(ServiceIP(ip=ip))
    for name, phone in parse_contacts(contacts):
        service.contacts.append(ServiceContact(name=name, phone=phone))
    service.ip_count = to_int(values.get("ip_count")) or len(ips)
    db.add(service)
    db.commit()
    db.refresh(service)
    return service


def update_service(
    db: Session,
    service: Service,
    values: dict[str, str],
    static_ips_text: str = "",
    contacts=None,
) -> Service:
    _apply(db, service, values)
    set_contacts(service, parse_contacts(contacts))
    ips = parse_static_ips(static_ips_text)
    existing = {row.ip: row for row in service.static_ips}
    if ips:
        if not to_int(values.get("ip_count")):
            service.ip_count = len(ips)
    else:
        service.ip_count = to_int(values.get("ip_count"))
    # IPهای حذف‌شده را جدا کن و بعد از flush، IPهای جدید را اضافه کن؛
    # وگرنه درج قبل از حذف با قید یکتای (service_id, ip) خطا می‌دهد.
    for ip, row in list(existing.items()):
        if ip not in ips:
            service.static_ips.remove(row)
    db.flush()
    for ip in ips:
        if ip not in existing:
            service.static_ips.append(ServiceIP(ip=ip))
    db.commit()
    db.refresh(service)
    return service


def service_values(service: Service) -> dict[str, str]:
    values = {
        "code": service.code,
        "customer_id": str(service.customer_id),
        "pop_site_id": str(service.pop_site_id or ""),
        "archive_no": service.archive_no,
        "contract_physical": service.contract_physical,
        "medium": service.medium,
        "service_type": service.service_type,
        "bandwidth_mbps": str(service.bandwidth_mbps or ""),
        "ip_count": str(service.ip_count or ""),
        "start_date": service.start_date,
        "reseller": service.reseller,
        "station_ip": service.station_ip or "",
        "ap_ip": service.ap_ip or "",
        "radio_model": service.radio_model,
        "ap_owner": service.ap_owner,
        "station_owner": service.station_owner,
        "address": service.address,
        "form_no": service.form_no,
        "technical_approved": "1" if service.technical_approved else "",
        "sales_approved": "1" if service.sales_approved else "",
        "finance_approved": "1" if service.finance_approved else "",
    }
    return {key: clean(value) for key, value in values.items()}


def search_services(
    db: Session,
    q: str = "",
    customer_id: int = 0,
    service_type: str = "",
    pop_site_id: int = 0,
) -> list[Service]:
    query = db.query(Service)
    q = clean(q)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Service.code.ilike(like),
                Service.archive_no.ilike(like),
                Service.service_type.ilike(like),
                Service.medium.ilike(like),
                Service.station_ip.ilike(like),
                Service.ap_ip.ilike(like),
                Service.customer.has(Customer.company_name.ilike(like)),
                Service.customer.has(Customer.full_name.ilike(like)),
                Service.pop_site.has(PopSite.name.ilike(like)),
                Service.contacts.any(
                    or_(
                        ServiceContact.name.ilike(like),
                        ServiceContact.phone.ilike(like),
                    )
                ),
            )
        )
    if customer_id:
        query = query.filter(Service.customer_id == customer_id)
    if pop_site_id:
        query = query.filter(Service.pop_site_id == pop_site_id)
    if service_type:
        query = query.filter(Service.service_type == service_type)
    return query.order_by(Service.created_at.desc()).limit(500).all()


def service_type_options(db: Session) -> list[str]:
    rows = (
        db.query(Service.service_type)
        .filter(Service.service_type != "")
        .distinct()
        .order_by(Service.service_type)
        .all()
    )
    return [row[0] for row in rows]
