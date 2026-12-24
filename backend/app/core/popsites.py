"""منطق پاپ سایت‌ها — ثبت، ویرایش، اعتبارسنجی IP و جستجو."""
from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import PopSite, Service
from .services import clean, normalize_ip

POP_SITE_FIELDS = [
    "name",
    "address",
    "location",
    "responsible",
    "mobile",
    "link_type",
    "ip_ap",
    "ip_station",
    "ip_switch",
]

_IP_FIELDS = ("ip_ap", "ip_station", "ip_switch")


def _apply(popsite: PopSite, values: dict[str, str]) -> None:
    name = clean(values.get("name"))
    if not name:
        raise ValueError("نام پاپ سایت الزامی است")
    popsite.name = name
    popsite.address = clean(values.get("address"))
    popsite.location = clean(values.get("location"))
    popsite.responsible = clean(values.get("responsible"))
    popsite.mobile = clean(values.get("mobile"))
    popsite.link_type = clean(values.get("link_type"))
    for field in _IP_FIELDS:
        setattr(popsite, field, normalize_ip(values.get(field, ""), field.upper().replace("_", " ")))


def create_popsite(db: Session, values: dict[str, str]) -> PopSite:
    popsite = PopSite()
    _apply(popsite, {key: clean(values.get(key)) for key in POP_SITE_FIELDS})
    db.add(popsite)
    db.commit()
    db.refresh(popsite)
    return popsite


def update_popsite(db: Session, popsite: PopSite, values: dict[str, str]) -> PopSite:
    _apply(popsite, {key: clean(values.get(key)) for key in POP_SITE_FIELDS})
    db.commit()
    db.refresh(popsite)
    return popsite


def popsite_values(popsite: PopSite) -> dict[str, str]:
    return {key: clean(getattr(popsite, key, "")) for key in POP_SITE_FIELDS}


def search_popsites(db: Session, q: str = "") -> list[PopSite]:
    query = db.query(PopSite)
    q = clean(q)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                PopSite.name.ilike(like),
                PopSite.address.ilike(like),
                PopSite.location.ilike(like),
                PopSite.responsible.ilike(like),
                PopSite.mobile.ilike(like),
                PopSite.link_type.ilike(like),
                PopSite.ip_ap.ilike(like),
                PopSite.ip_station.ilike(like),
                PopSite.ip_switch.ilike(like),
            )
        )
    return query.order_by(PopSite.name).limit(500).all()


def popsite_options(db: Session) -> list[dict]:
    """فهرست سادهٔ پاپ سایت‌ها برای انتخاب در فرم سرویس."""
    rows = (
        db.query(PopSite.id, PopSite.name, PopSite.location)
        .order_by(PopSite.name)
        .all()
    )
    return [{"id": row[0], "name": row[1], "location": row[2]} for row in rows]


def service_count(db: Session, popsite_id: int) -> int:
    return (
        db.query(Service).filter(Service.pop_site_id == popsite_id).count()
    )
