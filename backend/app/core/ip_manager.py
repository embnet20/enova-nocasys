"""مدیریت IP — گروه‌ها، رنج‌ها، سابنت‌ها، نقش‌ها و اختصاص IP به مشتری و سرویس."""
from __future__ import annotations

import ipaddress
import math
import uuid

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from ..models import (
    IP_ROLE_LABELS,
    Customer,
    IPAssignment,
    IPGroup,
    IPRange,
    IPRole,
    IPSubnet,
    Service,
)

_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
PER_PAGE = 256

RANGE_TYPE_LABELS = {
    "private": "Private (خصوصی)",
    "public": "Public (عمومی)",
}

# نقش‌های پیش‌فرض (اولین اجرا)؛ از تنظیمات مدیریت IP قابل تغییرند.
DEFAULT_ROLES = [
    ("router2", "روتر 2"),
    ("router4", "روتر 4"),
    ("ap", "آنتن AP"),
    ("station", "آنتن ST"),
    ("customer_router", "روتر مشتری"),
    ("pop_switch", "سوئیچ پاپ سایت"),
]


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


def _clean_range_type(value, default: str = "private") -> str:
    value = clean(value).lower()
    if not value:
        return default
    if value not in RANGE_TYPE_LABELS:
        raise ValueError("نوع رنج باید public یا private باشد")
    return value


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
    if net.prefixlen < 16 or net.prefixlen > 32:
        raise ValueError("پیشوند رنج باید بین /16 تا /32 باشد (مثلاً /24)")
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
# نقش‌های IP (قابل تنظیم از تنظیمات مدیریت IP)
# ---------------------------------------------------------------------------
def ensure_defaults(db: Session) -> None:
    """اگر هیچ نقشی ثبت نشده باشد، نقش‌های پیش‌فرض ساخته می‌شوند."""
    if db.query(IPRole).count():
        return
    for index, (code, label) in enumerate(DEFAULT_ROLES):
        db.add(IPRole(code=code, label=label, sort_order=index))
    db.commit()


def list_roles(db: Session) -> list[IPRole]:
    return db.query(IPRole).order_by(IPRole.sort_order, IPRole.id).all()


def role_items(db: Session) -> list[dict]:
    return [{"code": role.code, "label": role.label} for role in list_roles(db)]


def role_label_map(db: Session) -> dict[str, str]:
    """کد نقش ← برچسب؛ نقش‌های تنظیمات روی برچسب‌های قدیمی اولویت دارند."""
    mapping = dict(IP_ROLE_LABELS)
    for role in db.query(IPRole).all():
        mapping[role.code] = role.label
    return mapping


def _allowed_role_codes(db: Session) -> set[str]:
    codes = {role.code for role in db.query(IPRole).all()}
    return codes | set(IP_ROLE_LABELS)


def _valid_role(db: Session, role: str, allow_empty: bool = False) -> str:
    role = clean(role)
    if not role:
        if allow_empty:
            return ""
        raise ValueError("نقش انتخاب‌شده معتبر نیست")
    if role not in _allowed_role_codes(db):
        raise ValueError("نقش انتخاب‌شده معتبر نیست")
    return role


def _clean_role_label(db: Session, label: str, exclude_id: int | None = None) -> str:
    label = clean(label)
    if not label:
        raise ValueError("نام نقش الزامی است")
    if len(label) > 120:
        raise ValueError("نام نقش حداکثر ۱۲۰ کاراکتر است")
    query = db.query(IPRole).filter(IPRole.label == label)
    if exclude_id is not None:
        query = query.filter(IPRole.id != exclude_id)
    if query.first():
        raise ValueError("نقشی با این نام قبلاً ثبت شده است")
    return label


def create_role(db: Session, label: str) -> IPRole:
    rows = list_roles(db)
    next_order = (max((row.sort_order or 0) for row in rows) + 1) if rows else 0
    role = IPRole(
        code="r" + uuid.uuid4().hex[:10],
        label=_clean_role_label(db, label),
        sort_order=next_order,
    )
    db.add(role)
    db.commit()
    db.refresh(role)
    return role


def update_role(db: Session, role: IPRole, label: str) -> IPRole:
    role.label = _clean_role_label(db, label, exclude_id=role.id)
    db.commit()
    db.refresh(role)
    return role


def delete_role(db: Session, role: IPRole) -> None:
    if db.query(IPAssignment).filter(IPAssignment.role == role.code).first():
        raise ValueError("این نقش برای IPهای اختصاص‌یافته استفاده شده و قابل حذف نیست")
    db.delete(role)
    db.commit()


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


def _require_service_owner(
    db: Session, customer_id: int = 0, service_id: int = 0
) -> tuple[Customer, Service]:
    customer = db.get(Customer, customer_id) if customer_id else None
    if customer is None:
        raise ValueError("انتخاب مشتری الزامی است")
    service = db.get(Service, service_id) if service_id else None
    if service is None:
        raise ValueError("انتخاب سرویس الزامی است")
    if service.customer_id != customer.id:
        raise ValueError("سرویس انتخاب‌شده متعلق به این مشتری نیست")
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
    range_type: str = "private",
) -> list[IPRange]:
    nets = parse_networks(text)
    group = _get_group(db, group_id)
    customer, service = _resolve_owner(db, customer_id, service_id)
    range_type = _clean_range_type(range_type)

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
            range_type=range_type,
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
    range_type: str = "",
) -> IPRange:
    group = _get_group(db, group_id)
    customer, service = _resolve_owner(db, customer_id, service_id)
    row.group_id = group.id if group else None
    row.customer_id = customer.id if customer else None
    row.service_id = service.id if service else None
    if clean(range_type):
        row.range_type = _clean_range_type(range_type)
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
    if db.query(IPSubnet).filter(IPSubnet.range_id == row.id).first():
        raise ValueError("از این رنج سابنت اختصاص داده شده است؛ ابتدا سابنت‌ها را آزاد کنید")
    db.delete(row)
    db.commit()


def range_summary(db: Session, row: IPRange) -> dict:
    net = _network_of(row)
    # همهٔ آدرس‌های رنج (حتی آدرس اول با اکتت آخر 0 و آدرس آخر) قابل استفاده‌اند.
    usable = net.num_addresses
    assignments = db.query(IPAssignment).filter(IPAssignment.range_id == row.id).all()
    assigned_ips = {item.ip for item in assignments}
    subnets = db.query(IPSubnet).filter(IPSubnet.range_id == row.id).all()
    # هر سابنت اختصاص‌یافته با تمام آدرس‌هایش (شبکه، برادکست و میزبان‌ها) اشغال حساب می‌شود؛
    # مثلاً /29 در کل ۸ آدرس را اشغال می‌کند.
    subnet_addrs: set[str] = set()
    for sub_row in subnets:
        try:
            sub = ipaddress.ip_network(sub_row.cidr, strict=False)
        except ValueError:
            continue
        for addr in sub:
            if addr in net:
                subnet_addrs.add(str(addr))
    occupied = assigned_ips | subnet_addrs
    return {
        "network": str(net.network_address),
        "broadcast": str(net.broadcast_address),
        "netmask": str(net.netmask),
        "prefix": net.prefixlen,
        "total_addresses": net.num_addresses,
        "usable": usable,
        "assigned": len(occupied),
        "reserved": len(subnet_addrs - assigned_ips),
        "subnets": len(subnets),
        "free": max(0, usable - len(occupied)),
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
# سابنت‌های داخل رنج (مثلاً /29 از /24)
# ---------------------------------------------------------------------------
def normalize_subnet_prefix(row: IPRange, prefix) -> int:
    net = _network_of(row)
    try:
        value = int(prefix)
    except (TypeError, ValueError):
        value = 29
    if value <= net.prefixlen or value > 32:
        value = 29 if 29 > net.prefixlen else min(32, net.prefixlen + 1)
    return value


def _subnet_usable_ips(sub: ipaddress.IPv4Network) -> list[str]:
    # /32 یک IP و /31 هر دو IP را قابل استفاده دارد؛ در /30 و بزرگ‌تر شبکه و برادکست رزرو است.
    if sub.prefixlen == 32:
        return [str(sub.network_address)]
    if sub.prefixlen == 31:
        return [str(sub.network_address), str(sub.broadcast_address)]
    base = int(sub.network_address)
    return [
        str(ipaddress.IPv4Address(base + offset))
        for offset in range(1, sub.num_addresses - 1)
    ]


def free_subnets(
    db: Session, row: IPRange, prefix=29, limit: int | None = None
) -> list[dict]:
    """سابنت‌های آزاد و هم‌تراز داخل رنج با پیشوند مشخص (از /29 تا /32)؛ بدون محدودیت تعداد."""
    net = _network_of(row)
    prefix = normalize_subnet_prefix(row, prefix)
    if prefix <= net.prefixlen or prefix > 32:
        return []
    occupied_nets = [
        ipaddress.ip_network(item.cidr, strict=False)
        for item in db.query(IPSubnet).filter(IPSubnet.range_id == row.id).all()
    ]
    assigned_addrs = [
        ipaddress.ip_address(ip)
        for (ip,) in db.query(IPAssignment.ip)
        .filter(IPAssignment.range_id == row.id)
        .all()
    ]
    result: list[dict] = []
    for sub in net.subnets(new_prefix=prefix):
        if any(sub.overlaps(other) for other in occupied_nets):
            continue
        if any(addr in sub for addr in assigned_addrs):
            continue
        ips = _subnet_usable_ips(sub)
        if not ips:
            continue
        result.append(
            {
                "cidr": str(sub),
                "network": str(sub.network_address),
                "broadcast": str(sub.broadcast_address),
                "prefix": sub.prefixlen,
                "ips": ips,
                # تعداد کل آدرس‌های سابنت (مثلاً /29 = ۸) برای نمایش
                "ip_count": sub.num_addresses,
            }
        )
        if limit is not None and len(result) >= limit:
            break
    return result


def list_subnets(db: Session, row: IPRange) -> list[IPSubnet]:
    rows = (
        db.query(IPSubnet)
        .options(
            joinedload(IPSubnet.customer),
            joinedload(IPSubnet.service),
            joinedload(IPSubnet.assignments).joinedload(IPAssignment.customer),
            joinedload(IPSubnet.assignments).joinedload(IPAssignment.service),
        )
        .filter(IPSubnet.range_id == row.id)
        .all()
    )
    rows.sort(key=lambda item: int(ipaddress.ip_network(item.cidr, strict=False).network_address))
    for item in rows:
        item.assignments.sort(key=lambda a: (_ip_sort_key(a.ip), a.id))
    return rows


def service_subnets(db: Session, service_id: int) -> list[IPSubnet]:
    rows = (
        db.query(IPSubnet)
        .options(
            joinedload(IPSubnet.range),
            joinedload(IPSubnet.assignments),
        )
        .filter(IPSubnet.service_id == service_id)
        .all()
    )
    rows.sort(key=lambda item: int(ipaddress.ip_network(item.cidr, strict=False).network_address))
    for item in rows:
        item.assignments.sort(key=lambda a: (_ip_sort_key(a.ip), a.id))
    return rows


def allocate_subnet(
    db: Session,
    row: IPRange,
    cidr_text: str,
    customer_id: int = 0,
    service_id: int = 0,
    ip_roles: dict[str, str] | None = None,
    note: str = "",
) -> IPSubnet:
    """اختصاص یک سابنت (مثلاً /29) از رنج به مشتری و سرویس با نقش هر IP."""
    customer, service = _require_service_owner(db, customer_id, service_id)
    net = _network_of(row)
    text = normalize_digits(cidr_text)
    if not text or "/" not in text:
        raise ValueError("آدرس سابنت (مثلاً 10.20.30.8/29) الزامی است")
    try:
        sub = ipaddress.ip_network(text, strict=True)
    except ValueError:
        raise ValueError(
            f"سابنت «{text}» معتبر نیست یا با مرز شبکه هم‌تراز نیست"
        ) from None
    if sub.version != 4:
        raise ValueError("فقط سابنت‌های IPv4 پشتیبانی می‌شوند")
    if sub.prefixlen <= net.prefixlen or sub.prefixlen > 32:
        raise ValueError(
            f"پیشوند سابنت باید بزرگ‌تر از رنج /{net.prefixlen} و حداکثر /32 باشد"
        )
    if not sub.subnet_of(net):
        raise ValueError(f"سابنت {sub} داخل رنج {row.cidr} نیست")

    for existing in db.query(IPSubnet).all():
        if ipaddress.ip_network(existing.cidr, strict=False).overlaps(sub):
            raise ValueError(
                f"سابنت {sub} با سابنت ثبت‌شدهٔ {existing.cidr} هم‌پوشانی دارد"
            )

    conflicts = []
    for item in db.query(IPAssignment).filter(IPAssignment.range_id == row.id).all():
        try:
            addr = ipaddress.ip_address(item.ip)
        except ValueError:
            continue
        if addr in sub:
            conflicts.append(item.ip)
    if conflicts:
        raise ValueError(
            "برخی IPهای این سابنت قبلاً اختصاص داده شده‌اند: " + "، ".join(conflicts)
        )

    ip_roles = ip_roles or {}
    sub_row = IPSubnet(
        range_id=row.id,
        cidr=str(sub),
        network=str(sub.network_address),
        broadcast=str(sub.broadcast_address),
        prefix=sub.prefixlen,
        customer_id=customer.id,
        service_id=service.id,
        note=clean(note),
    )
    db.add(sub_row)
    db.flush()

    for ip in _subnet_usable_ips(sub):
        role = _valid_role(db, ip_roles.get(ip, ""), allow_empty=True)
        db.add(
            IPAssignment(
                range_id=row.id,
                subnet_id=sub_row.id,
                ip=ip,
                role=role,
                customer_id=customer.id,
                service_id=service.id,
                note="",
            )
        )
    db.commit()
    db.refresh(sub_row)
    return sub_row


def delete_subnet(db: Session, subnet: IPSubnet) -> None:
    """آزادسازی سابنت و همهٔ IPهای آن."""
    db.query(IPAssignment).filter(IPAssignment.subnet_id == subnet.id).delete(
        synchronize_session=False
    )
    db.delete(subnet)
    db.commit()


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
    """لیست IPهای رنج؛ هر سابنت اختصاص‌یافته یک ردیف با IPهای زیرمجموعه دارد."""
    net = _network_of(row)
    total_addresses = net.num_addresses
    labels = role_label_map(db)
    assigned = {
        item.ip: item
        for item in db.query(IPAssignment)
        .options(
            joinedload(IPAssignment.customer),
            joinedload(IPAssignment.service),
            joinedload(IPAssignment.range),
            joinedload(IPAssignment.subnet),
        )
        .filter(IPAssignment.range_id == row.id)
        .all()
    }
    parsed_subnets: list[tuple[int, IPSubnet, ipaddress.IPv4Network]] = []
    subnets = (
        db.query(IPSubnet)
        .options(
            joinedload(IPSubnet.customer),
            joinedload(IPSubnet.service),
        )
        .filter(IPSubnet.range_id == row.id)
        .all()
    )
    for sub_row in subnets:
        try:
            sub_net = ipaddress.ip_network(sub_row.cidr, strict=False)
        except ValueError:
            continue
        parsed_subnets.append((int(sub_net.network_address), sub_row, sub_net))
    parsed_subnets.sort(key=lambda item: item[0])

    reserved: dict[str, IPSubnet] = {}
    for _, sub_row, sub_net in parsed_subnets:
        if sub_net.prefixlen > 30:
            continue
        for addr in (sub_net.network_address, sub_net.broadcast_address):
            if addr in net:
                reserved[str(addr)] = sub_row

    q = clean(q)
    status = status if status in ("all", "free", "assigned") else "all"
    needle = q.lower()

    def matches(parts: list[str]) -> bool:
        if not needle:
            return True
        hay = " ".join(part for part in parts if part)
        return needle in hay.lower()

    def assignment_parts(a: IPAssignment) -> list[str]:
        return [
            a.ip,
            labels.get(a.role, a.role or ""),
            a.note or "",
            a.customer.display_name if a.customer else "",
            a.service.code if a.service else "",
            a.subnet.cidr if a.subnet else "",
        ]

    matched: list[dict] = []
    base = int(net.network_address)
    end = base + total_addresses - 1
    addr_int = base
    sub_index = 0
    free_run: list[dict] = []
    assigned_run: list[dict] = []
    assigned_key = None

    def flush_free() -> None:
        if not free_run:
            return
        if status != "assigned":
            parts: list[str] = []
            for ch in free_run:
                parts.extend([ch["ip"], "آزاد"])
            if matches(parts):
                matched.append(
                    {
                        "type": "group",
                        "kind": "free",
                        "start": free_run[0]["ip"],
                        "end": free_run[-1]["ip"],
                        "count": len(free_run),
                        "customer": None,
                        "service": None,
                        "children": list(free_run),
                    }
                )
        free_run.clear()

    def flush_assigned() -> None:
        nonlocal assigned_key
        if not assigned_run:
            assigned_key = None
            return
        if status != "free":
            parts = []
            for ch in assigned_run:
                parts.extend(assignment_parts(ch["assignment"]))
            if matches(parts):
                first = assigned_run[0]["assignment"]
                matched.append(
                    {
                        "type": "group",
                        "kind": "assigned",
                        "start": assigned_run[0]["ip"],
                        "end": assigned_run[-1]["ip"],
                        "count": len(assigned_run),
                        "customer": first.customer,
                        "service": first.service,
                        "children": list(assigned_run),
                    }
                )
        assigned_run.clear()
        assigned_key = None

    while addr_int <= end:
        if sub_index < len(parsed_subnets) and parsed_subnets[sub_index][0] == addr_int:
            flush_free()
            flush_assigned()
            _, sub_row, sub_net = parsed_subnets[sub_index]
            sub_index += 1
            children: list[dict] = []
            parts = [
                sub_row.cidr,
                sub_row.note or "",
                sub_row.customer.display_name if sub_row.customer else "",
                sub_row.service.code if sub_row.service else "",
            ]
            for offset in range(sub_net.num_addresses):
                ip = str(sub_net.network_address + offset)
                a = assigned.get(ip)
                is_reserved = (
                    sub_net.prefixlen <= 30
                    and offset in (0, sub_net.num_addresses - 1)
                    and a is None
                )
                children.append(
                    {"ip": ip, "assignment": a, "reserved": is_reserved}
                )
                if a is not None:
                    parts.extend(assignment_parts(a))
                else:
                    parts.append(ip)
                    if is_reserved:
                        parts.append("رزرو")
            addr_int += sub_net.num_addresses
            if status == "free":
                continue
            if matches(parts):
                matched.append(
                    {"type": "subnet", "subnet": sub_row, "children": children}
                )
            continue
        ip = str(ipaddress.IPv4Address(addr_int))
        addr_int += 1
        assignment = assigned.get(ip)
        if assignment is not None and assignment.subnet_id:
            flush_free()
            flush_assigned()
            continue
        reserved_sub = reserved.get(ip)
        if assignment is None and reserved_sub is None:
            # IP آزاد: ردیف‌های آزاد پشت‌سرهم در یک ردیف تجمیعی نمایش داده می‌شوند.
            flush_assigned()
            free_run.append({"ip": ip, "assignment": None})
            continue
        if assignment is None:
            # رزرو شبکه/برادکست سابنت
            flush_free()
            flush_assigned()
            if status in ("free", "assigned"):
                continue
            parts = [
                ip,
                reserved_sub.cidr,
                reserved_sub.customer.display_name if reserved_sub.customer else "",
                reserved_sub.service.code if reserved_sub.service else "",
                "رزرو",
            ]
            if matches(parts):
                matched.append(
                    {
                        "type": "ip",
                        "ip": ip,
                        "assignment": None,
                        "reserved_subnet": reserved_sub,
                    }
                )
            continue
        # IP اختصاص‌یافته: ردیف‌های پشت‌سرهم با همان مشتری و سرویس تجمیع می‌شوند.
        flush_free()
        if status == "free":
            continue
        key = (assignment.customer_id, assignment.service_id)
        if assigned_run and key != assigned_key:
            flush_assigned()
        if not assigned_run:
            assigned_key = key
        assigned_run.append({"ip": ip, "assignment": assignment})

    flush_free()
    flush_assigned()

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
    customer, service = _require_service_owner(db, customer_id, service_id)
    role = _valid_role(db, clean(role) or "other")

    net = _network_of(row)
    reserved: dict[str, str] = {}
    for sub_row in db.query(IPSubnet).filter(IPSubnet.range_id == row.id).all():
        sub = ipaddress.ip_network(sub_row.cidr, strict=False)
        if sub.prefixlen > 30:
            continue
        reserved[str(sub.network_address)] = sub_row.cidr
        reserved[str(sub.broadcast_address)] = sub_row.cidr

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
        ip = str(addr)
        if ip in reserved:
            raise ValueError(
                f"آدرس {ip} برای شبکه/برادکست سابنت {reserved[ip]} رزرو شده است"
            )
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
    assignment.role = _valid_role(db, role, allow_empty=True)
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


def group_assignments_by_type(
    assignments: list[IPAssignment], labels: dict[str, str]
) -> dict:
    """IPهای رنج‌های public به‌عنوان IP اینترنتی و IPهای private بر اساس نقش."""
    public_ips: list[str] = []
    private_roles: dict[str, list[str]] = {}
    for item in assignments:
        is_public = bool(item.range and item.range.range_type == "public")
        if is_public:
            public_ips.append(item.ip)
        else:
            label = labels.get(item.role, item.role) if item.role else "بدون نقش"
            private_roles.setdefault(label, []).append(item.ip)
    public_ips.sort(key=_ip_sort_key)
    for ips in private_roles.values():
        ips.sort(key=_ip_sort_key)
    return {"public_ips": public_ips, "private_roles": private_roles}


def service_ip_groups(db: Session, service_id: int) -> dict:
    assignments = service_assignments(db, service_id)
    return group_assignments_by_type(assignments, role_label_map(db))


def customer_service_ip_map(
    db: Session, customer_id: int, services: list[Service]
) -> list[dict]:
    """برای هر سرویس مشتری: سابنت‌ها، سابنت‌های تخصیص‌یافته و IPهای همان سرویس."""
    ranges_by_service: dict[int, list[IPRange]] = {}
    for row in customer_ranges(db, customer_id):
        if row.service_id:
            ranges_by_service.setdefault(row.service_id, []).append(row)
    subnets_by_service: dict[int, list[IPSubnet]] = {}
    customer_subnets = (
        db.query(IPSubnet)
        .options(joinedload(IPSubnet.range), joinedload(IPSubnet.assignments))
        .filter(
            or_(
                IPSubnet.customer_id == customer_id,
                IPSubnet.service.has(Service.customer_id == customer_id),
            )
        )
        .all()
    )
    for item in customer_subnets:
        item.assignments.sort(key=lambda a: (_ip_sort_key(a.ip), a.id))
        subnets_by_service.setdefault(item.service_id, []).append(item)
    for items in subnets_by_service.values():
        items.sort(
            key=lambda item: int(ipaddress.ip_network(item.cidr, strict=False).network_address)
        )
    assigns_by_service: dict[int, list[IPAssignment]] = {}
    for item in customer_assignments(db, customer_id):
        assigns_by_service.setdefault(item.service_id, []).append(item)
    labels = role_label_map(db)
    result: list[dict] = []
    for service in services:
        svc_ranges = ranges_by_service.get(service.id, [])
        svc_subnets = subnets_by_service.get(service.id, [])
        svc_assigns = assigns_by_service.get(service.id, [])
        if svc_ranges or svc_subnets or svc_assigns:
            grouped = group_assignments_by_type(svc_assigns, labels)
            total_ips = sum(sub.total_ips for sub in svc_subnets) + sum(
                1 for item in svc_assigns if not item.subnet_id
            )
            result.append(
                {
                    "service": service,
                    "ranges": svc_ranges,
                    "subnets": svc_subnets,
                    "assignments": svc_assigns,
                    "total_ips": total_ips,
                    "public_ips": grouped["public_ips"],
                    "private_roles": grouped["private_roles"],
                }
            )
    return result


def customer_assignments(db: Session, customer_id: int) -> list[IPAssignment]:
    rows = (
        db.query(IPAssignment)
        .options(
            joinedload(IPAssignment.range),
            joinedload(IPAssignment.service),
            joinedload(IPAssignment.subnet),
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
        .options(joinedload(IPAssignment.range), joinedload(IPAssignment.subnet))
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
        contacts = "، ".join(
            f"{row.name} ({row.phone})" if row.name and row.phone else (row.name or row.phone)
            for row in service.contacts
        )
        data.setdefault(str(service.customer_id), []).append(
            {
                "id": service.id,
                "label": label,
                "code": service.code,
                "service_type": service.service_type or "",
                "medium": service.medium or "",
                "bandwidth_mbps": service.bandwidth_mbps or 0,
                "station_ip": service.station_ip or "",
                "ap_ip": service.ap_ip or "",
                "contacts": contacts,
                "address": service.address or "",
            }
        )
    return data
