"""منطق مشتریان (حقوقی و حقیقی) — اعتبارسنجی، کد یکتا و جستجو."""
from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import Customer
from .jalali import normalize_date_input

TYPE_LEGAL = "legal"
TYPE_INDIVIDUAL = "individual"
TYPE_LABELS = {TYPE_LEGAL: "حقوقی (شرکتی)", TYPE_INDIVIDUAL: "حقیقی (شخصی)"}
STATUS_LABELS = {"active": "فعال", "inactive": "غیرفعال"}
GENDER_LABELS = {"male": "مرد", "female": "زن", "other": "سایر"}

CUSTOMER_FIELDS = [
    "code",
    "type",
    "status",
    "alias",
    "national_id",
    "address",
    "postal_code",
    "company_name",
    "company_alias",
    "technical_contact",
    "contact_person",
    "phone",
    "economic_code",
    "registration_no",
    "registration_date",
    "first_name",
    "middle_name",
    "last_name",
    "full_name",
    "mobile",
    "work_phone",
    "gender",
    "job",
    "father_name",
]


def clean(value) -> str:
    return str(value or "").strip()


def normalize_type(value: str) -> str:
    value = clean(value)
    if value not in TYPE_LABELS:
        raise ValueError("نوع مشتری نامعتبر است")
    return value


def next_code(db: Session) -> str:
    """کد پیشنهادی یکتا برای مشتری جدید."""
    last = db.query(Customer).order_by(Customer.id.desc()).first()
    number = (last.id if last else 0) + 1
    while True:
        code = f"C-{number:05d}"
        if not db.query(Customer).filter(Customer.code == code).first():
            return code
        number += 1


def _ensure_code(db: Session, code: str, exclude_id: int | None = None) -> str:
    code = clean(code)
    if not code:
        raise ValueError("کد مشتری الزامی است")
    query = db.query(Customer).filter(Customer.code == code)
    if exclude_id is not None:
        query = query.filter(Customer.id != exclude_id)
    if query.first():
        raise ValueError("کد مشتری تکراری است")
    return code


def _apply(customer: Customer, values: dict[str, str]) -> None:
    customer.type = normalize_type(values.get("type", ""))
    status = clean(values.get("status")) or "active"
    if status not in STATUS_LABELS:
        raise ValueError("وضعیت مشتری نامعتبر است")
    customer.status = status

    if customer.type == TYPE_LEGAL:
        customer.company_name = clean(values.get("company_name"))
        if not customer.company_name:
            raise ValueError("نام شرکت الزامی است")
        customer.company_alias = clean(values.get("company_alias"))
        customer.technical_contact = clean(values.get("technical_contact"))
        customer.contact_person = clean(values.get("contact_person"))
        customer.phone = clean(values.get("phone"))
        customer.economic_code = clean(values.get("economic_code"))
        customer.registration_no = clean(values.get("registration_no"))
        customer.registration_date = normalize_date_input(values.get("registration_date"))
        # پاک‌سازی فیلدهای مخصوص نوع حقیقی
        for field in (
            "first_name", "middle_name", "last_name", "full_name",
            "mobile", "work_phone", "gender", "job", "father_name",
        ):
            setattr(customer, field, "")
    else:
        customer.first_name = clean(values.get("first_name"))
        customer.middle_name = clean(values.get("middle_name"))
        customer.last_name = clean(values.get("last_name"))
        customer.full_name = clean(values.get("full_name")) or " ".join(
            part
            for part in (customer.first_name, customer.middle_name, customer.last_name)
            if part
        )
        if not customer.full_name:
            raise ValueError("نام کامل مشتری الزامی است")
        customer.mobile = clean(values.get("mobile"))
        customer.work_phone = clean(values.get("work_phone"))
        customer.gender = clean(values.get("gender"))
        customer.job = clean(values.get("job"))
        customer.father_name = clean(values.get("father_name"))
        # پاک‌سازی فیلدهای مخصوص نوع حقوقی (نام شرکت برای حقیقی معتبر است)
        for field in (
            "company_alias", "technical_contact", "contact_person",
            "phone", "economic_code", "registration_no", "registration_date",
        ):
            setattr(customer, field, "")

    customer.alias = clean(values.get("alias"))
    customer.national_id = clean(values.get("national_id"))
    customer.address = clean(values.get("address"))
    customer.postal_code = clean(values.get("postal_code"))


def create_customer(db: Session, values: dict[str, str]) -> Customer:
    values = {key: clean(values.get(key)) for key in CUSTOMER_FIELDS}
    if not values.get("code"):
        values["code"] = next_code(db)
    customer = Customer(code=_ensure_code(db, values["code"]))
    _apply(customer, values)
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def update_customer(db: Session, customer: Customer, values: dict[str, str]) -> Customer:
    values = {key: clean(values.get(key)) for key in CUSTOMER_FIELDS}
    customer.code = _ensure_code(db, values.get("code") or "", exclude_id=customer.id)
    _apply(customer, values)
    db.commit()
    db.refresh(customer)
    return customer


def customer_values(customer: Customer) -> dict[str, str]:
    return {key: clean(getattr(customer, key, "")) for key in CUSTOMER_FIELDS}


def search_customers(
    db: Session, q: str = "", type_: str = "", status: str = ""
) -> list[Customer]:
    query = db.query(Customer)
    q = clean(q)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Customer.code.ilike(like),
                Customer.company_name.ilike(like),
                Customer.company_alias.ilike(like),
                Customer.full_name.ilike(like),
                Customer.mobile.ilike(like),
                Customer.phone.ilike(like),
                Customer.national_id.ilike(like),
                Customer.alias.ilike(like),
            )
        )
    if type_ in TYPE_LABELS:
        query = query.filter(Customer.type == type_)
    if status in STATUS_LABELS:
        query = query.filter(Customer.status == status)
    return query.order_by(Customer.created_at.desc()).limit(500).all()
