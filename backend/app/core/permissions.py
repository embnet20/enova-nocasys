"""گروه‌های کاربری و دسترسی منوها (خواندن / خواندن و نوشتن)."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from ..models import CallQueue, Employee, UserGroup

MENU_LABELS = {
    "dashboard": "داشبورد",
    "customers": "مشتریان",
    "services": "سرویس‌ها",
    "ip_manager": "مدیریت IP",
    "pop_sites": "پاپ سایت‌ها",
    "support": "پشتیبانی (بررسی سرویس)",
    "tickets": "تیکت‌ها",
    "reports": "گزارش‌ها",
    "chat": "گفتگو با دستیار",
    "integrations": "اتصالات",
}

LEVEL_LABELS = {
    "none": "بدون دسترسی",
    "read": "فقط خواندن",
    "write": "خواندن و نوشتن",
}

# دسترسی پیش‌فرض کارمندی که در هیچ گروهی نیست (رفتار قبلی سامانه)
DEFAULT_AGENT = {
    "dashboard": "read",
    "customers": "read",
    "services": "read",
    "ip_manager": "read",
    "pop_sites": "read",
    "support": "write",
    "tickets": "write",
    "chat": "write",
}


def parse_permissions(raw) -> dict[str, str]:
    """تبدیل متن JSON ذخیره‌شده به دیکشنری تمیز دسترسی‌ها."""
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw or "{}")
        except (TypeError, ValueError):
            data = {}
    if not isinstance(data, dict):
        data = {}
    result: dict[str, str] = {}
    for menu in MENU_LABELS:
        level = str(data.get(menu, "none") or "none")
        result[menu] = level if level in ("read", "write") else "none"
    return result


def dump_permissions(perms: dict) -> str:
    clean = parse_permissions(perms)
    return json.dumps(clean, ensure_ascii=False)


def normalize_level(level: str) -> str:
    level = (level or "none").strip()
    return level if level in LEVEL_LABELS else "none"


def permissions_for(user: Employee | None) -> dict[str, str]:
    """دسترسی‌های نهایی کاربر: مدیر کامل، کارمند بر اساس گروه."""
    if user is None:
        return {}
    if user.role == "admin":
        return {menu: "write" for menu in MENU_LABELS}
    group = user.group
    if group is None:
        return dict(DEFAULT_AGENT)
    return parse_permissions(group.permissions)


def has_permission(user: Employee | None, menu: str, level: str = "read") -> bool:
    if user is None:
        return False
    granted = permissions_for(user).get(menu, "none")
    if granted == "write":
        return True
    return granted == "read" and level == "read"


def group_rows(db: Session) -> list[dict]:
    groups = db.query(UserGroup).order_by(UserGroup.id).all()
    return [
        {
            "group": group,
            "perms": parse_permissions(group.permissions),
            "member_count": db.query(Employee).filter(Employee.group_id == group.id).count(),
            "call_queue_label": call_queue_label(group),
        }
        for group in groups
    ]


def call_queue_label(group: UserGroup | None) -> str:
    queue = group.call_queue if group is not None else None
    if queue is None:
        return "—"
    return f"{queue.name} ({queue.number})"


def _clean_call_queue(db: Session, call_queue_id: int | None) -> int | None:
    if not call_queue_id:
        return None
    queue = db.get(CallQueue, int(call_queue_id))
    if queue is None:
        raise ValueError("صف تماس انتخاب‌شده معتبر نیست")
    return queue.id


def _clean_name(name: str, db: Session, exclude_id: int | None = None) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("نام گروه الزامی است")
    query = db.query(UserGroup).filter(UserGroup.name == name)
    if exclude_id is not None:
        query = query.filter(UserGroup.id != exclude_id)
    if query.first():
        raise ValueError("گروهی با این نام قبلاً ثبت شده است")
    return name


def create_group(
    db: Session, name: str, perms: dict, call_queue_id: int | None = None
) -> UserGroup:
    group = UserGroup(
        name=_clean_name(name, db),
        permissions=dump_permissions(perms),
        call_queue_id=_clean_call_queue(db, call_queue_id),
    )
    db.add(group)
    db.commit()
    db.refresh(group)
    return group


def update_group(
    db: Session,
    group: UserGroup,
    name: str,
    perms: dict,
    call_queue_id: int | None = None,
) -> UserGroup:
    group.name = _clean_name(name, db, exclude_id=group.id)
    group.permissions = dump_permissions(perms)
    group.call_queue_id = _clean_call_queue(db, call_queue_id)
    db.commit()
    db.refresh(group)
    return group


def delete_group(db: Session, group: UserGroup) -> None:
    if db.query(Employee).filter(Employee.group_id == group.id).count():
        raise ValueError("این گروه به کارمندانی اختصاص دارد؛ ابتدا گروه آن‌ها را تغییر دهید")
    db.delete(group)
    db.commit()


def group_options(db: Session) -> list[UserGroup]:
    return db.query(UserGroup).order_by(UserGroup.name).all()


def ensure_default_group(db: Session) -> None:
    """اگر هیچ گروهی وجود ندارد، گروه پیش‌فرض کارمند پشتیبانی را بسازد."""
    if db.query(UserGroup).count():
        return
    group = UserGroup(
        name="کارمند پشتیبانی",
        permissions=dump_permissions(DEFAULT_AGENT),
    )
    db.add(group)
    db.flush()
    db.query(Employee).filter(
        Employee.group_id.is_(None), Employee.role != "admin"
    ).update({"group_id": group.id}, synchronize_session=False)
    db.commit()
