"""حساب کارمندان و احراز هویت پنل‌ها."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Employee
from .security import hash_password, verify_password

ROLE_LABELS = {"admin": "مدیر سامانه", "agent": "کارمند پشتیبانی"}


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def ensure_default_admin(db: Session) -> Employee | None:
    """اگر هیچ کارمندی وجود ندارد، یک حساب مدیر از تنظیمات بسازد."""
    if db.query(Employee).count():
        return None
    password = settings.admin_password or settings.web_password or "admin123"
    employee = Employee(
        username=(settings.admin_username or "admin").strip(),
        full_name="مدیر سامانه",
        role="admin",
        password_hash=hash_password(password),
        active=True,
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def authenticate(db: Session, username: str, password: str) -> Employee | None:
    username = (username or "").strip()
    if not username or not password:
        return None
    employee = db.query(Employee).filter(Employee.username == username).first()
    if employee is None or not employee.active:
        return None
    if not verify_password(password, employee.password_hash):
        return None
    employee.last_login_at = utcnow()
    db.commit()
    return employee


def create_employee(
    db: Session,
    username: str,
    password: str,
    full_name: str = "",
    role: str = "agent",
    phone: str = "",
) -> Employee:
    username = (username or "").strip()
    if not username:
        raise ValueError("نام کاربری الزامی است")
    if len(password or "") < 6:
        raise ValueError("رمز عبور باید حداقل ۶ نویسه باشد")
    if role not in ROLE_LABELS:
        raise ValueError("نقش نامعتبر است")
    if db.query(Employee).filter(Employee.username == username).first():
        raise ValueError("این نام کاربری قبلاً ثبت شده است")
    employee = Employee(
        username=username,
        full_name=(full_name or "").strip(),
        role=role,
        phone=(phone or "").strip(),
        password_hash=hash_password(password),
        active=True,
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def update_employee(
    db: Session,
    employee: Employee,
    full_name: str,
    role: str,
    phone: str,
    active: bool,
    password: str = "",
) -> Employee:
    if role not in ROLE_LABELS:
        raise ValueError("نقش نامعتبر است")
    if password and len(password) < 6:
        raise ValueError("رمز عبور باید حداقل ۶ نویسه باشد")
    if employee.role == "admin" and (role != "admin" or not active):
        admins = (
            db.query(Employee)
            .filter(
                Employee.role == "admin",
                Employee.active.is_(True),
                Employee.id != employee.id,
            )
            .count()
        )
        if admins == 0:
            raise ValueError("حداقل یک مدیر فعال باید باقی بماند")
    employee.full_name = (full_name or "").strip()
    employee.role = role
    employee.phone = (phone or "").strip()
    employee.active = active
    if password:
        employee.password_hash = hash_password(password)
    db.commit()
    db.refresh(employee)
    return employee


def employee_rows(db: Session) -> list[dict]:
    employees = db.query(Employee).order_by(Employee.created_at).all()
    return [
        {
            "employee": employee,
            "role_label": ROLE_LABELS.get(employee.role, employee.role),
        }
        for employee in employees
    ]


def employee_count(db: Session) -> int:
    return db.query(func.count(Employee.id)).scalar() or 0
