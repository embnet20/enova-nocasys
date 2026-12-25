"""مدیریت IP — رنج‌های /24، محاسبه خودکار سابنت/CIDR و اختصاص IP به مشتری و سرویس."""
from __future__ import annotations

import ipaddress
import math

from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from ..models import (
    IP_ROLE_LABELS,
    Customer,
    IPAssignment,
    IPRange,
    Service,
)

IP_ROLES = IP_ROLE_LABELS
_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
PER_PAGE = 256


def clean(value) -> str:
    return str(value or "").strip()


def normalize_digits(value) -> str:
    return clean(value).translate(_MAP)


def normalize_ip(value: str) -> str:
    text = normalize_digits(value)
    if not text:
        return ""
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        raise ValueError(f"آدرس «{text}» یک IP معتبر نیست") from None


def parse_network(value: str) -> ipaddress.IPv4Network:
    """تبدیل ورودی به رنج معتبر؛ اگر پیشوند نباشد /24 فرض می‌شود."""
    text = normalize_digits(value)
    if not text:
        raise ValueError("آدرس رنج IP الزامی است")
    if "/" not in text:
        text = f"{text}/24"
    try:
        net = ipaddress.ip_network(text, strict=False)
    except ValueError:
        raise ValueError(f"رنج «{text}» معتبر نیست") from None
    if net.version != 4:
        raise ValueError("فقط رنج‌های IPv4 پشتیبانی می‌شوند")
    if net.prefixlen < 16 or net.prefixlen > 30:
        raise ValueError("پیشوند رنج باید بین /16 تا /30 باشد (مثلاً /24)")
    return net


def parse_networks(text: str) -> list[ipaddress.IPv4Network]:
    tokens = str(text or "").replace(",", "\n").replace(";", "\n").split()
    if not tokens:
        raise ValueError("حداقل یک رنج IP وارد کنید")
    nets: list[ipaddress.IPv4Network] = []
    for token in tokens:
        net = parse_network(token)
        if net not in nets:
            nets.append(net)
    for i in range(len(nets)):
        for j in range(i + 1, len(nets)):
            if nets[i].overlaps(nets[j]):
                raise ValueError(f"رنج‌های {nets[i]} و {nets[j]} با هم هم‌پوشانی دارند")
    return nets


def _network_of(row: IPRange) -> ipaddress.IPv4Network:
    return ipaddress.ip_network(row.cidr, strict=False)


def _ip_sort_key(ip: str) -> int:
    try:
        return int(ipaddress.ip_address(ip))
    except ValueError:
        return 0


# ---------------------------------------------------------------------------
# رنج‌ها
# ---------------------------------------------------------------------------
def create_ranges(
    db: Session, text: str, customer_id: int = 0, notes: str = ""
) -> list[IPRange]:
    nets = parse_networks(text)
    customer = db.get(Customer, customer_id) if customer_id else None
    if customer_id and customer is None:
        raise ValueError("مشتری انتخاب‌شده معتبر نیست")

    for row in db.query(IPRange).all():
        existing = _network_of(row)
        for net in nets:
            if existing.overlaps(net):
                raise ValueError(
                    f"رنج {net} با رنج ثبت‌شدهٔ {row.cidr} هم‌پوشانی دارد"
                )

    created: list[IPRange] = []
    for net in nets:
        row = IPRange(
            cidr=str(net),
            network=str(net.network_address),
            broadcast=str(net.broadcast_address),
            prefix=net.prefixlen,
            customer_id=customer.id if customer else None,
            notes=clean(notes),
        )
        db.add(row)
        created.append(row)
    db.commit()
    for row in created:
        db.refresh(row)
    return created


def update_range(
    db: Session, row: IPRange, customer_id: int = 0, notes: str = ""
) -> IPRange:
    customer = db.get(Customer, customer_id) if customer_id else None
    if customer_id and customer is None:
        raise ValueError("مشتری انتخاب‌شده معتبر نیست")
    row.customer_id = customer.id if customer else None
    row.notes = clean(notes)
    db.commit()
    db.refresh(row)
    return row


def delete_range(db: Session, row: IPRange) -> None:
    count = db.query(IPAssignment).filter(IPAssignment.range_id == row.id).count()
    if count:
        raise ValueError(
            "برای این رنج IP اختصاص داده شده است؛ ابتدا IPها را آزاد کنید"
        )
    db.delete(row)
    db.commit()


def range_summary(db: Session, row: IPRange) -> dict:
    net = _network_of(row)
    usable = max(0, net.num_addresses - 2)
    assigned = (
        db.query(IPAssignment).filter(IPAssignment.range_id == row.id).count()
    )
    return {
        "network": str(net.network_address),
        "broadcast": str(net.broadcast_address),
        "netmask": str(net.netmask),
        "prefix": net.prefixlen,
        "total_addresses": net.num_addresses,
        "usable": usable,
        "assigned": assigned,
        "free": max(0, usable - assigned),
    }


def search_ranges(db: Session, q: str = "") -> list[IPRange]:
    query = db.query(IPRange)
    q = clean(q)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                IPRange.cidr.ilike(like),
                IPRange.network.ilike(like),
                IPRange.notes.ilike(like),
                IPRange.customer.has(Customer.code.ilike(like)),
                IPRange.customer.has(Customer.company_name.ilike(like)),
                IPRange.customer.has(Customer.full_name.ilike(like)),
                IPRange.customer.has(Customer.alias.ilike(like)),
            )
        )
    rows = query.all()
    rows.sort(key=lambda row: int(_network_of(row).network_address))
    return rows


# ---------------------------------------------------------------------------
# لیست IPهای هر رنج
# ---------------------------------------------------------------------------
def list_hosts(
    db: Session,
    row: IPRange,
    status: str = "all",
    q: str = "",
    page: int = 1,
    per_page: int = PER_PAGE,
) -> dict:
    """لیست IPهای قابل استفادهٔ رنج همراه با وضعیت آزاد/اختصاص‌یافته."""
    net = _network_of(row)
    usable = max(0, net.num_addresses - 2)
    assigned = {
        item.ip: item
        for item in db.query(IPAssignment)
        .options(
            joinedload(IPAssignment.customer),
            joinedload(IPAssignment.service),
            joinedload(IPAssignment.range),
        )
        .filter(IPAssignment.range_id == row.id)
        .all()
    }
    q = clean(q)
    status = status if status in ("all", "free", "assigned") else "all"
    needle = q.lower()
    base = int(net.network_address)

    matched: list[dict] = []
    for offset in range(1, usable + 1):
        ip = str(ipaddress.IPv4Address(base + offset))
        assignment = assigned.get(ip)
        if status == "free" and assignment is not None:
            continue
        if status == "assigned" and assignment is None:
            continue
        if needle:
            hay = ip
            if assignment is not None:
                hay = " ".join(
                    part
                    for part in (
                        ip,
                        assignment.role_label,
                        assignment.note or "",
                        assignment.customer.display_name
                        if assignment.customer
                        else "",
                        assignment.service.code if assignment.service else "",
                    )
                    if part
                )
            if needle not in hay.lower():
                continue
        matched.append({"ip": ip, "assignment": assignment})

    total = len(matched)
    pages = max(1, math.ceil(total / per_page)) if total else 1
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1
    page = min(max(1, page), pages)
    start = (page - 1) * per_page
    return {
        "rows": matched[start : start + per_page],
        "page": page,
        "pages": pages,
        "total": total,
    }


# ---------------------------------------------------------------------------
# اختصاص و آزادسازی IP
# ---------------------------------------------------------------------------
def assign_ips(
    db: Session,
    row: IPRange,
    ips: list[str],
    customer_id: int = 0,
    service_id: int = 0,
    role: str = "",
    note: str = "",
) -> int:
    customer = db.get(Customer, customer_id) if customer_id else None
    if customer is None:
        raise ValueError("انتخاب مشتری الزامی است")
    service = db.get(Service, service_id) if service_id else None
    if service is None:
        raise ValueError("انتخاب سرویس الزامی است")
    if service.customer_id != customer.id:
        raise ValueError("سرویس انتخاب‌شده متعلق به این مشتری نیست")
    role = clean(role) or "other"
    if role not in IP_ROLES:
        raise ValueError("نقش انتخاب‌شده معتبر نیست")

    net = _network_of(row)
    clean_ips: list[str] = []
    for raw in ips:
        text = normalize_digits(raw)
        if not text:
            continue
        try:
            addr = ipaddress.ip_address(text)
        except ValueError:
            raise ValueError(f"آدرس «{text}» یک IP معتبر نیست") from None
        if addr.version != 4 or addr not in net:
            raise ValueError(f"آدرس {addr} داخل رنج {row.cidr} نیست")
        if addr == net.network_address or addr == net.broadcast_address:
            raise ValueError(f"آدرس {addr} رزرو شده است (شبکه یا برادکست)")
        ip = str(addr)
        if ip not in clean_ips:
            clean_ips.append(ip)
    if not clean_ips:
        raise ValueError("حداقل یک IP آزاد را انتخاب کنید")

    existing = (
        db.query(IPAssignment).filter(IPAssignment.ip.in_(clean_ips)).all()
    )
    if existing:
        raise ValueError(
            "این IP قبلاً اختصاص داده شده است: "
            + "، ".join(item.ip for item in existing)
        )

    for ip in clean_ips:
        db.add(
            IPAssignment(
                range_id=row.id,
                ip=ip,
                role=role,
                customer_id=customer.id,
                service_id=service.id,
                note=clean(note),
            )
        )
    db.commit()
    return len(clean_ips)


def update_assignment(
    db: Session, assignment: IPAssignment, role: str = "", note: str = ""
) -> IPAssignment:
    role = clean(role)
    if role not in IP_ROLES:
        raise ValueError("نقش انتخاب‌شده معتبر نیست")
    assignment.role = role
    assignment.note = clean(note)
    db.commit()
    db.refresh(assignment)
    return assignment


def delete_assignment(db: Session, assignment: IPAssignment) -> None:
    db.delete(assignment)
    db.commit()


# ---------------------------------------------------------------------------
# اتصال به مشتری و سرویس
# ---------------------------------------------------------------------------
def customer_ranges(db: Session, customer_id: int) -> list[IPRange]:
    rows = (
        db.query(IPRange).filter(IPRange.customer_id == customer_id).all()
    )
    rows.sort(key=lambda row: int(_network_of(row).network_address))
    return rows


def customer_assignments(db: Session, customer_id: int) -> list[IPAssignment]:
    rows = (
        db.query(IPAssignment)
        .options(
            joinedload(IPAssignment.range),
            joinedload(IPAssignment.service),
        )
        .join(Service, IPAssignment.service_id == Service.id)
        .filter(Service.customer_id == customer_id)
        .all()
    )
    rows.sort(key=lambda item: (_ip_sort_key(item.ip), item.id))
    return rows


def service_assignments(db: Session, service_id: int) -> list[IPAssignment]:
    rows = (
        db.query(IPAssignment)
        .options(joinedload(IPAssignment.range))
        .filter(IPAssignment.service_id == service_id)
        .all()
    )
    rows.sort(key=lambda item: (_ip_sort_key(item.ip), item.id))
    return rows


def customer_services_payload(db: Session) -> dict:
    """نقشهٔ مشتری ← سرویس‌ها برای انتخاب پویا در فرم اختصاص IP."""
    data: dict[str, list[dict]] = {}
    for service in db.query(Service).order_by(Service.code).all():
        label = service.code
        if service.service_type:
            label += f" — {service.service_type}"
        if service.station_ip:
            label += f" · ST: {service.station_ip}"
        data.setdefault(str(service.customer_id), []).append(
            {"id": service.id, "label": label}
        )
    return data
