"""گزارش‌ها و آمار داشبورد بر پایهٔ مشتریان، سرویس‌ها و پاپ سایت‌ها."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import Customer, PopSite, Service


def build_report(db: Session) -> dict:
    now = dt.datetime.now(dt.timezone.utc)
    last_30 = now - dt.timedelta(days=30)

    customers_total = db.query(func.count(Customer.id)).scalar() or 0
    legal = (
        db.query(func.count(Customer.id)).filter(Customer.type == "legal").scalar() or 0
    )
    individual = (
        db.query(func.count(Customer.id))
        .filter(Customer.type == "individual")
        .scalar()
        or 0
    )
    active_customers = (
        db.query(func.count(Customer.id))
        .filter(Customer.status == "active")
        .scalar()
        or 0
    )

    services_total = db.query(func.count(Service.id)).scalar() or 0
    bandwidth = db.query(func.coalesce(func.sum(Service.bandwidth_mbps), 0)).scalar() or 0
    new_services = (
        db.query(func.count(Service.id))
        .filter(Service.created_at >= last_30)
        .scalar()
        or 0
    )
    approved = (
        db.query(func.count(Service.id))
        .filter(
            Service.technical_approved.is_(True),
            Service.sales_approved.is_(True),
            Service.finance_approved.is_(True),
        )
        .scalar()
        or 0
    )
    pop_sites_total = db.query(func.count(PopSite.id)).scalar() or 0
    services_with_pop = (
        db.query(func.count(Service.id))
        .filter(Service.pop_site_id.isnot(None))
        .scalar()
        or 0
    )

    def grouped(column, label_key: str) -> list[dict]:
        rows = (
            db.query(column, func.count(Service.id))
            .filter(column.isnot(None), column != "")
            .group_by(column)
            .order_by(func.count(Service.id).desc())
            .limit(12)
            .all()
        )
        return [{label_key: value or "نامشخص", "count": count} for value, count in rows]

    by_service_type = grouped(Service.service_type, "name")
    by_medium = grouped(Service.medium, "name")

    pop_rows = (
        db.query(PopSite.id, PopSite.name, func.count(Service.id))
        .outerjoin(Service, Service.pop_site_id == PopSite.id)
        .group_by(PopSite.id, PopSite.name)
        .order_by(func.count(Service.id).desc(), PopSite.name)
        .limit(12)
        .all()
    )
    by_pop_site = [{"name": name, "count": count} for _, name, count in pop_rows]

    customer_rows = (
        db.query(Customer.code, Customer.type, Customer.company_name, Customer.full_name,
                 func.count(Service.id))
        .join(Service, Service.customer_id == Customer.id)
        .group_by(Customer.id, Customer.code, Customer.type, Customer.company_name,
                  Customer.full_name)
        .order_by(func.count(Service.id).desc())
        .limit(8)
        .all()
    )
    top_customers = [
        {
            "code": code,
            "name": company_name if type_ == "legal" else full_name,
            "count": count,
        }
        for code, type_, company_name, full_name, count in customer_rows
    ]

    recent_services = (
        db.query(Service).order_by(Service.created_at.desc()).limit(8).all()
    )
    recent_customers = (
        db.query(Customer).order_by(Customer.created_at.desc()).limit(8).all()
    )

    return {
        "customers_total": customers_total,
        "legal": legal,
        "individual": individual,
        "active_customers": active_customers,
        "services_total": services_total,
        "bandwidth": int(bandwidth or 0),
        "new_services": new_services,
        "approved": approved,
        "pending_approval": services_total - approved,
        "pop_sites_total": pop_sites_total,
        "services_with_pop": services_with_pop,
        "services_without_pop": services_total - services_with_pop,
        "by_service_type": by_service_type,
        "by_medium": by_medium,
        "by_pop_site": by_pop_site,
        "top_customers": top_customers,
        "recent_services": recent_services,
        "recent_customers": recent_customers,
    }
