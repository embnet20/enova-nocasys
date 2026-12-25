"""مدیریت IP — گروه‌ها، رنج‌های /24، محاسبه خودکار سابنت/CIDR و اختصاص IP به مشتری و سرویس."""
from __future__ import annotations

import ipaddress
import math

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from ..models import (
    IP_ROLE_LABELS,
    Customer,
    IPAssignment,
    IPGroup,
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
# گروه‌های IP
# ---------------------------------------------------------------------------
def _clean_group_name(db: Session, name: str, exclude_id: int | None = None) -> str:
    name = clean(name)
    if not name:
        raise ValueError("نام گروه الزامی است")
    if len(name) > 150:
        raise ValueError("نام گروه حداکثر ۱۵۰ کاراکتر است")
    query = db.query(IPGroup).filter(IPGroup.name == name)
    if exclude_id is not None:
        query = query.filter(IPGroup.id != exclude_id)
    if query.first():
        raise ValueError("گروهی با این نام قبلاً ثبت شده است")
    return name


def create_group(db: Session, name: str, description: str = "") -> IPGroup:
    group = IPGroup(
        name=_clean_group_name(db, name),
        description=clean(description),
    )
    db.add(group)
    db.commit()
    db.refresh(group)
    return group


def update_group(
    db: Session, group: IPGroup, name: str, description: str = ""
) -> IPGroup:
    group.name = _clean_group_name(db, name, exclude_id=group.id)
    group.description = clean(description)
    db.commit()
    db.refresh(group)
    return group


def delete_group(db: Session, group: IPGroup) -> None:
    count = db.query(IPRange).filter(IPRange.group_id == group.id).count()
    if count:
        raise ValueError(
            "این گروه دارای رنج است؛ ابتدا رنج‌ها را به گروه دیگری منتقل یا حذف کنید"
        )
    db.delete(group)
    db.commit()


def list_groups(db: Session) -> list[dict]:
    groups = db.query(IPGroup).order_by(IPGroup.name).all()
    counts = dict(
        db.query(IPRange.group_id, func.count(IPRange.id))
        .filter(IPRange.group_id.isnot(None))
        .group_by(IPRange.group_id)
        .all()
    )
    return [
        {"group": group, "range_count": counts.get(group.id, 0)}
        for group in groups
    ]


def group_options(db: Session) -> list[IPGroup]:
    return db.query(IPGroup).order_by(IPGroup.name).all()


def _get_group(db: Session, group_id: int = 0) -> IPGroup | None:
    if not group_id:
        return None
    group = db.get(IPGroup, group_id)
    if group is None:
        raise ValueError("گروه انتخاب‌شده معتبر نیست")
    return group


def _resolve_owner(
    db: Session, customer_id: int = 0, service_id: int = 0
) -> tuple[Customer | None, Service | None]:
    """مشتری و سرویس مالک رنج؛ اگر سرویس داده شود مشتری از آن مشخص می‌شود."""
    service = db.get(Service, service_id) if service_id else None
    if service_id and service is None:
        raise ValueError("سرویس انتخاب‌شده معتبر نیست")
    customer = db.get(Customer, customer_id) if customer_id else None
    if customer_id and customer is None:
        raise ValueError("مشتری انتخاب‌شده معتبر نیست")
    if service is not None:
        if customer is not None and service.customer_id != customer.id:
            raise ValueError("سرویس انتخاب‌شده متعلق به این مشتری نیست")
        customer = service.customer or db.get(Customer, service.customer_id)
    return customer, service


# ---------------------------------------------------------------------------
# رنج‌ها
# ---------------------------------------------------------------------------
def create_ranges(
    db: Session,
    text: str,
    customer_id: int = 0,
    notes: str = "",
    group_id: int = 0,
    service_id: int = 0,
) -> list[IPRange]:
    nets = parse_networks(text)
    group = _get_group(db, group_id)
    customer, service = _resolve_owner(db, customer_id, service_id)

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
            group_id=group.id if group else None,
            customer_id=customer.id if customer else None,
            service_id=service.id if service else None,
            notes=clean(notes),
        )
        db.add(row)
        created.append(row)
    db.commit()
    for row in created:
        db.refresh(row)
    return created


def update_range(
    db: Session,
    row: IPRange,
    customer_id: int = 0,
    notes: str = "",
    group_id: int = 0,
    service_id: int = 0,
) -> IPRange:
    group = _get_group(db, group_id)
    customer, service = _resolve_owner(db, customer_id, service_id)
    row.group_id = group.id if group else None
    row.customer_id = customer.id if customer else None
    row.service_id = service.id if service else None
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


def search_ranges(
    db: Session, q: str = "", group_filter: str = ""
) -> list[IPRange]:
    query = db.query(IPRange).options(
        joinedload(IPRange.group),
        joinedload(IPRange.customer),
        joinedload(IPRange.service),
    )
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
                IPRange.group.has(IPGroup.name.ilike(like)),
                IPRange.service.has(Service.code.ilike(like)),
            )
        )
    group_filter = clean(str(group_filter or ""))
    if group_filter == "none":
        query = query.filter(IPRange.group_id.is_(None))
    elif group_filter.isdigit():
        query = query.filter(IPRange.group_id == int(group_filter))
    rows = query.all()
    rows.sort(key=lambda row: int(_network_of(row).network_address))
    return rows


def _stat_rows(db: Session, ranges: list[IPRange]) -> list[dict]:
    return [
        {"range": row, "stats": range_summary(db, row)} for row in ranges
    ]


def grouped_ranges(
    db: Session, q: str = "", group_filter: str = ""
) -> list[dict]:
    """رنج‌ها گروه‌بندی‌شده بر اساس گروه IP، همراه با بخش «بدون گروه»."""
    ranges = search_ranges(db, q, group_filter)
    by_group: dict = {}
    for row in ranges:
        by_group.setdefault(row.group_id, []).append(row)
    group_filter = clean(str(group_filter or ""))
    sections: list[dict] = []
    for group in db.query(IPGroup).order_by(IPGroup.name).all():
        if group_filter == "none":
            continue
        if group_filter.isdigit() and str(group.id) != group_filter:
            continue
        items = by_group.get(group.id, [])
        if not items and not (q or group_filter):
            continue
        sections.append({"group": group, "rows": _stat_rows(db, items)})
    if group_filter in ("", "none"):
        ungrouped = by_group.get(None, [])
        if ungrouped or group_filter == "none" or (not q and not sections):
            sections.append({"group": None, "rows": _stat_rows(db, ungrouped)})
    return sections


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
        db.query(IPRange)
        .options(joinedload(IPRange.group), joinedload(IPRange.service))
        .filter(
            or_(
                IPRange.customer_id == customer_id,
                IPRange.service.has(Service.customer_id == customer_id),
            )
        )
        .all()
    )
    rows.sort(key=lambda row: int(_network_of(row).network_address))
    return rows


def service_ranges(db: Session, service_id: int) -> list[IPRange]:
    rows = (
        db.query(IPRange)
        .options(joinedload(IPRange.group))
        .filter(IPRange.service_id == service_id)
        .all()
    )
    rows.sort(key=lambda row: int(_network_of(row).network_address))
    return rows


def customer_service_ip_map(
    db: Session, customer_id: int, services: list[Service]
) -> list[dict]:
    """برای هر سرویس مشتری: سابنت‌ها و IPهای اختصاص‌یافته به همان سرویس."""
    ranges_by_service: dict[int, list[IPRange]] = {}
    for row in customer_ranges(db, customer_id):
        if row.service_id:
            ranges_by_service.setdefault(row.service_id, []).append(row)
    assigns_by_service: dict[int, list[IPAssignment]] = {}
    for item in customer_assignments(db, customer_id):
        assigns_by_service.setdefault(item.service_id, []).append(item)
    result: list[dict] = []
    for service in services:
        svc_ranges = ranges_by_service.get(service.id, [])
        svc_assigns = assigns_by_service.get(service.id, [])
        if svc_ranges or svc_assigns:
            result.append(
                {
                    "service": service,
                    "ranges": svc_ranges,
                    "assignments": svc_assigns,
                }
            )
    return result


def customer_assignments(db: Session, customer_id: int) -> list[IPAssignment]:
    rows = (
        db.query(IPAssignment)
        .options(
            joinedload(IPAssignment.range),
            joinedload(IPAssignment.service),
        )
        .join(Service, IPAssignment.service_id == Service.id)
        .filter(
            or_(
                Service.customer_id == customer_id,
                IPAssignment.customer_id == customer_id,
            )
        )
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
