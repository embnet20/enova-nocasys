"""پنل ادمین و پنل کارمند: ورود، داشبورد، مشتریان، سرویس‌ها، گزارش و کارمندان."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..core import (
    auth,
    customers,
    ip_manager,
    permissions,
    popsites,
    reports,
    services,
    support_cases,
)
from ..core import tickets as tickets_core
from ..database import get_db
from ..models import CallQueue, Customer, Employee, PopSite, Service, UserGroup
from .common import (
    get_current_user,
    home_for,
    require_admin,
    require_permission,
    templates,
)

router = APIRouter()


# ---------- ورود / خروج ----------
@router.get("/", include_in_schema=False)
async def home(user: Employee | None = Depends(get_current_user)):
    return RedirectResponse(home_for(user), status_code=303)


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, user: Employee | None = Depends(get_current_user)):
    if user is not None:
        return RedirectResponse(home_for(user), status_code=303)
    return templates.TemplateResponse(
        "login.html", {"request": request, "error": None, "username": ""}
    )


@router.post("/login")
async def login(
    request: Request,
    username: str = Form(""),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    employee = auth.authenticate(db, username, password)
    if employee is None:
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "error": "نام کاربری یا رمز عبور اشتباه است",
                "username": username,
            },
            status_code=401,
        )
    request.session.clear()
    request.session["employee_id"] = employee.id
    return RedirectResponse(home_for(employee), status_code=303)


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# ---------- پنل ادمین: داشبورد و گزارش ----------
@router.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    return templates.TemplateResponse(
        "admin_dashboard.html",
        {"request": request, "report": reports.build_report(db)},
    )


@router.get("/admin/reports", response_class=HTMLResponse)
async def admin_reports(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("reports", "read")),
):
    return templates.TemplateResponse(
        "reports.html",
        {"request": request, "report": reports.build_report(db)},
    )


# ---------- مشتریان ----------
def _customer_form_context(
    db: Session, request: Request, values: dict, customer: Customer | None, error: str = ""
):
    return {
        "request": request,
        "values": values,
        "customer": customer,
        "error": error,
        "types": customers.TYPE_LABELS,
        "statuses": customers.STATUS_LABELS,
        "genders": customers.GENDER_LABELS,
    }


@router.get("/admin/customers", response_class=HTMLResponse)
async def admin_customers(
    request: Request,
    q: str = "",
    type: str = "",
    status: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("customers", "write")),
):
    return templates.TemplateResponse(
        "customers.html",
        {
            "request": request,
            "customers": customers.search_customers(db, q, type, status),
            "q": q,
            "type": type,
            "status": status,
            "can_edit": True,
        },
    )


@router.get("/admin/customers/new", response_class=HTMLResponse)
async def admin_customer_new(
    request: Request,
    type: str = "individual",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("customers", "write")),
):
    type_ = type if type in customers.TYPE_LABELS else customers.TYPE_INDIVIDUAL
    values = {key: "" for key in customers.CUSTOMER_FIELDS}
    values.update({"type": type_, "status": "active", "code": customers.next_code(db)})
    return templates.TemplateResponse(
        "customer_form.html", _customer_form_context(db, request, values, None)
    )


@router.post("/admin/customers")
async def admin_customer_create(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("customers", "write")),
):
    form = await request.form()
    values = {key: str(form.get(key, "")).strip() for key in customers.CUSTOMER_FIELDS}
    try:
        customer = customers.create_customer(db, values)
    except ValueError as exc:
        return templates.TemplateResponse(
            "customer_form.html",
            _customer_form_context(db, request, values, None, str(exc)),
            status_code=400,
        )
    return RedirectResponse(f"/admin/customers/{customer.id}?saved=1", status_code=303)


@router.get("/admin/customers/{cid}", response_class=HTMLResponse)
async def admin_customer_detail(
    cid: int,
    request: Request,
    saved: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("customers", "write")),
):
    customer = db.get(Customer, cid)
    if customer is None:
        raise HTTPException(404)
    can_view_tickets = permissions.has_permission(user, "tickets", "read")
    can_view_support = permissions.has_permission(user, "support", "read")
    can_view_ips = permissions.has_permission(user, "ip_manager", "read")
    return templates.TemplateResponse(
        "customer_detail.html",
        {
            "request": request,
            "customer": customer,
            "services": customer.services,
            "customer_tickets": tickets_core.customer_tickets(db, customer.id, user)
            if can_view_tickets
            else [],
            "can_view_tickets": can_view_tickets,
            "customer_support_tickets": support_cases.customer_tickets(db, customer.id)
            if can_view_support
            else [],
            "can_view_support": can_view_support,
            "customer_ip_ranges": ip_manager.customer_ranges(db, customer.id)
            if can_view_ips
            else [],
            "customer_ip_assignments": ip_manager.customer_assignments(db, customer.id)
            if can_view_ips
            else [],
            "customer_service_ips": ip_manager.customer_service_ip_map(
                db, customer.id, customer.services
            )
            if can_view_ips
            else [],
            "role_labels": ip_manager.role_label_map(db),
            "can_view_ips": can_view_ips,
            "saved": saved,
            "can_edit": True,
        },
    )


@router.get("/admin/customers/{cid}/edit", response_class=HTMLResponse)
async def admin_customer_edit(
    cid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("customers", "write")),
):
    customer = db.get(Customer, cid)
    if customer is None:
        raise HTTPException(404)
    return templates.TemplateResponse(
        "customer_form.html",
        _customer_form_context(
            db, request, customers.customer_values(customer), customer
        ),
    )


@router.post("/admin/customers/{cid}")
async def admin_customer_update(
    cid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("customers", "write")),
):
    customer = db.get(Customer, cid)
    if customer is None:
        raise HTTPException(404)
    form = await request.form()
    values = {key: str(form.get(key, "")).strip() for key in customers.CUSTOMER_FIELDS}
    try:
        customers.update_customer(db, customer, values)
    except ValueError as exc:
        return templates.TemplateResponse(
            "customer_form.html",
            _customer_form_context(db, request, values, customer, str(exc)),
            status_code=400,
        )
    return RedirectResponse(f"/admin/customers/{cid}?saved=1", status_code=303)


# ---------- سرویس‌ها ----------
def _service_form_context(
    db: Session,
    request: Request,
    values: dict,
    service: Service | None,
    static_ips: str = "",
    error: str = "",
    contacts: list[dict] | None = None,
):
    if contacts is None:
        contacts = (
            [{"name": row.name, "phone": row.phone} for row in service.contacts]
            if service is not None
            else []
        )
    return {
        "request": request,
        "values": values,
        "service": service,
        "static_ips": static_ips,
        "contacts": contacts,
        "customers": db.query(Customer).order_by(Customer.code).all(),
        "pop_sites": popsites.popsite_options(db),
        "error": error,
    }


def _read_service_form(form) -> tuple[dict, str, list[dict]]:
    values = {key: str(form.get(key, "")).strip() for key in services.SERVICE_FIELDS}
    for key in ("technical_approved", "sales_approved", "finance_approved"):
        values[key] = "1" if form.get(key) else ""
    names = form.getlist("contact_name")
    phones = form.getlist("contact_phone")
    contacts = [
        {
            "name": str(name).strip(),
            "phone": str(phones[idx]).strip() if idx < len(phones) else "",
        }
        for idx, name in enumerate(names)
    ]
    return values, str(form.get("static_ips", "")), contacts


# ---------- پاپ سایت‌ها ----------
def _popsite_form_context(
    request: Request, values: dict, popsite: PopSite | None, error: str = ""
):
    return {
        "request": request,
        "values": values,
        "popsite": popsite,
        "error": error,
    }


@router.get("/admin/pop-sites", response_class=HTMLResponse)
async def admin_popsites(
    request: Request,
    q: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("pop_sites", "write")),
):
    return templates.TemplateResponse(
        "popsites.html",
        {
            "request": request,
            "popsites": popsites.search_popsites(db, q),
            "q": q,
            "saved": "",
            "can_edit": True,
        },
    )


@router.get("/admin/pop-sites/new", response_class=HTMLResponse)
async def admin_popsite_new(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("pop_sites", "write")),
):
    values = {key: "" for key in popsites.POP_SITE_FIELDS}
    return templates.TemplateResponse(
        "popsite_form.html", _popsite_form_context(request, values, None)
    )


@router.post("/admin/pop-sites")
async def admin_popsite_create(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("pop_sites", "write")),
):
    form = await request.form()
    values = {key: str(form.get(key, "")).strip() for key in popsites.POP_SITE_FIELDS}
    try:
        popsite = popsites.create_popsite(db, values)
    except ValueError as exc:
        return templates.TemplateResponse(
            "popsite_form.html",
            _popsite_form_context(request, values, None, str(exc)),
            status_code=400,
        )
    return RedirectResponse(f"/admin/pop-sites/{popsite.id}?saved=1", status_code=303)


@router.get("/admin/pop-sites/{pid}", response_class=HTMLResponse)
async def admin_popsite_detail(
    pid: int,
    request: Request,
    saved: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("pop_sites", "write")),
):
    popsite = db.get(PopSite, pid)
    if popsite is None:
        raise HTTPException(404)
    return templates.TemplateResponse(
        "popsite_detail.html",
        {
            "request": request,
            "popsite": popsite,
            "services": popsite.services,
            "saved": saved,
            "can_edit": True,
        },
    )


@router.get("/admin/pop-sites/{pid}/edit", response_class=HTMLResponse)
async def admin_popsite_edit(
    pid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("pop_sites", "write")),
):
    popsite = db.get(PopSite, pid)
    if popsite is None:
        raise HTTPException(404)
    return templates.TemplateResponse(
        "popsite_form.html",
        _popsite_form_context(request, popsites.popsite_values(popsite), popsite),
    )


@router.post("/admin/pop-sites/{pid}")
async def admin_popsite_update(
    pid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("pop_sites", "write")),
):
    popsite = db.get(PopSite, pid)
    if popsite is None:
        raise HTTPException(404)
    form = await request.form()
    values = {key: str(form.get(key, "")).strip() for key in popsites.POP_SITE_FIELDS}
    try:
        popsites.update_popsite(db, popsite, values)
    except ValueError as exc:
        return templates.TemplateResponse(
            "popsite_form.html",
            _popsite_form_context(request, values, popsite, str(exc)),
            status_code=400,
        )
    return RedirectResponse(f"/admin/pop-sites/{pid}?saved=1", status_code=303)


@router.get("/agent/pop-sites", response_class=HTMLResponse)
async def agent_popsites(
    request: Request,
    q: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("pop_sites", "read")),
):
    return templates.TemplateResponse(
        "popsites.html",
        {
            "request": request,
            "popsites": popsites.search_popsites(db, q),
            "q": q,
            "saved": "",
            "can_edit": permissions.has_permission(user, "pop_sites", "write"),
        },
    )


@router.get("/agent/pop-sites/{pid}", response_class=HTMLResponse)
async def agent_popsite_detail(
    pid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("pop_sites", "read")),
):
    popsite = db.get(PopSite, pid)
    if popsite is None:
        raise HTTPException(404)
    return templates.TemplateResponse(
        "popsite_detail.html",
        {
            "request": request,
            "popsite": popsite,
            "services": popsite.services,
            "saved": "",
            "can_edit": permissions.has_permission(user, "pop_sites", "write"),
        },
    )


# ---------- سرویس‌ها ----------
@router.get("/admin/services", response_class=HTMLResponse)
async def admin_services(
    request: Request,
    q: str = "",
    service_type: str = "",
    pop_site_id: int = 0,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("services", "write")),
):
    return templates.TemplateResponse(
        "services.html",
        {
            "request": request,
            "services": services.search_services(
                db, q, service_type=service_type, pop_site_id=pop_site_id
            ),
            "q": q,
            "service_type": service_type,
            "pop_site_id": pop_site_id,
            "pop_sites": popsites.popsite_options(db),
            "service_types": services.service_type_options(db),
            "can_edit": True,
        },
    )


@router.get("/admin/services/new", response_class=HTMLResponse)
async def admin_service_new(
    request: Request,
    customer_id: int = 0,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("services", "write")),
):
    values = {key: "" for key in services.SERVICE_FIELDS}
    values["customer_id"] = str(customer_id or "")
    return templates.TemplateResponse(
        "service_form.html", _service_form_context(db, request, values, None)
    )


@router.post("/admin/services")
async def admin_service_create(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("services", "write")),
):
    form = await request.form()
    values, static_ips, contacts = _read_service_form(form)
    try:
        service = services.create_service(db, values, static_ips, contacts)
    except ValueError as exc:
        return templates.TemplateResponse(
            "service_form.html",
            _service_form_context(
                db, request, values, None, static_ips, str(exc), contacts
            ),
            status_code=400,
        )
    return RedirectResponse(f"/admin/services/{service.id}?saved=1", status_code=303)


@router.get("/admin/services/{sid}", response_class=HTMLResponse)
async def admin_service_detail(
    sid: int,
    request: Request,
    saved: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("services", "write")),
):
    service = db.get(Service, sid)
    if service is None:
        raise HTTPException(404)
    can_view_support = permissions.has_permission(user, "support", "read")
    support_tickets = (
        support_cases.previous_tickets(db, service.id, limit=100)
        if can_view_support
        else []
    )
    can_view_ips = permissions.has_permission(user, "ip_manager", "read")
    service_ip_assignments = (
        ip_manager.service_assignments(db, service.id) if can_view_ips else []
    )
    service_ip_ranges = (
        ip_manager.service_ranges(db, service.id) if can_view_ips else []
    )
    service_ip_subnets = (
        ip_manager.service_subnets(db, service.id) if can_view_ips else []
    )
    service_ip_groups = (
        ip_manager.service_ip_groups(db, service.id)
        if can_view_ips
        else {"public_ips": [], "private_roles": {}}
    )
    return templates.TemplateResponse(
        "service_detail.html",
        {
            "request": request,
            "service": service,
            "support_tickets": support_tickets,
            "can_view_support": can_view_support,
            "service_ip_assignments": service_ip_assignments,
            "service_ip_ranges": service_ip_ranges,
            "service_ip_subnets": service_ip_subnets,
            "service_ip_groups": service_ip_groups,
            "role_labels": ip_manager.role_label_map(db),
            "can_view_ips": can_view_ips,
            "saved": saved,
            "can_edit": True,
        },
    )


@router.get("/admin/services/{sid}/edit", response_class=HTMLResponse)
async def admin_service_edit(
    sid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("services", "write")),
):
    service = db.get(Service, sid)
    if service is None:
        raise HTTPException(404)
    return templates.TemplateResponse(
        "service_form.html",
        _service_form_context(
            db,
            request,
            services.service_values(service),
            service,
            "\n".join(service.static_ip_list),
        ),
    )


@router.post("/admin/services/{sid}")
async def admin_service_update(
    sid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("services", "write")),
):
    service = db.get(Service, sid)
    if service is None:
        raise HTTPException(404)
    form = await request.form()
    values, static_ips, contacts = _read_service_form(form)
    try:
        services.update_service(db, service, values, static_ips, contacts)
    except ValueError as exc:
        return templates.TemplateResponse(
            "service_form.html",
            _service_form_context(
                db, request, values, service, static_ips, str(exc), contacts
            ),
            status_code=400,
        )
    return RedirectResponse(f"/admin/services/{sid}?saved=1", status_code=303)


# ---------- مدیریت کارمندان ----------
@router.get("/admin/employees", response_class=HTMLResponse)
async def admin_employees(
    request: Request,
    error: str = "",
    saved: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    return templates.TemplateResponse(
        "employees.html",
        {
            "request": request,
            "employee_rows": auth.employee_rows(db),
            "groups": permissions.group_options(db),
            "error": error,
            "saved": saved,
        },
    )


@router.post("/admin/employees")
async def admin_employee_create(
    username: str = Form(...),
    password: str = Form(...),
    full_name: str = Form(""),
    role: str = Form("agent"),
    phone: str = Form(""),
    group_id: int = Form(0),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    try:
        auth.create_employee(
            db,
            username,
            password,
            full_name=full_name,
            role=role,
            phone=phone,
            group_id=group_id or None,
        )
    except ValueError as exc:
        return RedirectResponse(
            f"/admin/employees?error={quote(str(exc))}", status_code=303
        )
    return RedirectResponse("/admin/employees?saved=1", status_code=303)


@router.post("/admin/employees/{eid}/update")
async def admin_employee_update(
    eid: int,
    full_name: str = Form(""),
    role: str = Form("agent"),
    phone: str = Form(""),
    password: str = Form(""),
    group_id: int = Form(0),
    active: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    employee = db.get(Employee, eid)
    if employee is None:
        raise HTTPException(404)
    try:
        auth.update_employee(
            db,
            employee,
            full_name=full_name,
            role=role,
            phone=phone,
            active=bool(active),
            password=password,
            group_id=group_id or None,
        )
    except ValueError as exc:
        return RedirectResponse(
            f"/admin/employees?error={quote(str(exc))}", status_code=303
        )
    return RedirectResponse("/admin/employees?saved=1", status_code=303)


# ---------- گروه‌های کاربری ----------
@router.get("/admin/groups", response_class=HTMLResponse)
async def admin_groups(
    request: Request,
    error: str = "",
    saved: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    return templates.TemplateResponse(
        "groups.html",
        {
            "request": request,
            "group_rows": permissions.group_rows(db),
            "call_queues": db.query(CallQueue).order_by(CallQueue.number).all(),
            "default_perms": permissions.DEFAULT_AGENT,
            "error": error,
            "saved": saved,
        },
    )


def _optional_int(value) -> int | None:
    try:
        number = int(str(value or "0").strip() or "0")
    except (TypeError, ValueError):
        return None
    return number or None


@router.post("/admin/groups")
async def admin_group_create(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    form = await request.form()
    perms = {
        menu: str(form.get(f"perm_{menu}", "none"))
        for menu in permissions.MENU_LABELS
    }
    try:
        permissions.create_group(
            db,
            str(form.get("name", "")),
            perms,
            call_queue_id=_optional_int(form.get("call_queue_id")),
        )
    except ValueError as exc:
        return RedirectResponse(
            f"/admin/groups?error={quote(str(exc))}", status_code=303
        )
    return RedirectResponse("/admin/groups?saved=1", status_code=303)


@router.post("/admin/groups/{gid}/update")
async def admin_group_update(
    gid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    group = db.get(UserGroup, gid)
    if group is None:
        raise HTTPException(404)
    form = await request.form()
    perms = {
        menu: str(form.get(f"perm_{menu}", "none"))
        for menu in permissions.MENU_LABELS
    }
    try:
        permissions.update_group(
            db,
            group,
            str(form.get("name", "")),
            perms,
            call_queue_id=_optional_int(form.get("call_queue_id")),
        )
    except ValueError as exc:
        return RedirectResponse(
            f"/admin/groups?error={quote(str(exc))}", status_code=303
        )
    return RedirectResponse("/admin/groups?saved=1", status_code=303)


@router.post("/admin/groups/{gid}/delete")
async def admin_group_delete(
    gid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_admin),
):
    group = db.get(UserGroup, gid)
    if group is None:
        raise HTTPException(404)
    try:
        permissions.delete_group(db, group)
    except ValueError as exc:
        return RedirectResponse(
            f"/admin/groups?error={quote(str(exc))}", status_code=303
        )
    return RedirectResponse("/admin/groups?saved=1", status_code=303)


# ---------- پنل کارمند ----------
@router.get("/agent", response_class=HTMLResponse)
async def agent_dashboard(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("dashboard", "read")),
):
    report = reports.build_report(db)
    return templates.TemplateResponse(
        "agent_dashboard.html", {"request": request, "report": report}
    )


@router.get("/agent/customers", response_class=HTMLResponse)
async def agent_customers(
    request: Request,
    q: str = "",
    type: str = "",
    status: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("customers", "read")),
):
    return templates.TemplateResponse(
        "customers.html",
        {
            "request": request,
            "customers": customers.search_customers(db, q, type, status),
            "q": q,
            "type": type,
            "status": status,
            "can_edit": permissions.has_permission(user, "customers", "write"),
        },
    )


@router.get("/agent/customers/{cid}", response_class=HTMLResponse)
async def agent_customer_detail(
    cid: int,
    request: Request,
    saved: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("customers", "read")),
):
    customer = db.get(Customer, cid)
    if customer is None:
        raise HTTPException(404)
    can_view_tickets = permissions.has_permission(user, "tickets", "read")
    can_view_support = permissions.has_permission(user, "support", "read")
    can_view_ips = permissions.has_permission(user, "ip_manager", "read")
    return templates.TemplateResponse(
        "customer_detail.html",
        {
            "request": request,
            "customer": customer,
            "services": customer.services,
            "customer_tickets": tickets_core.customer_tickets(db, customer.id, user)
            if can_view_tickets
            else [],
            "can_view_tickets": can_view_tickets,
            "customer_support_tickets": support_cases.customer_tickets(db, customer.id)
            if can_view_support
            else [],
            "can_view_support": can_view_support,
            "customer_ip_ranges": ip_manager.customer_ranges(db, customer.id)
            if can_view_ips
            else [],
            "customer_ip_assignments": ip_manager.customer_assignments(db, customer.id)
            if can_view_ips
            else [],
            "customer_service_ips": ip_manager.customer_service_ip_map(
                db, customer.id, customer.services
            )
            if can_view_ips
            else [],
            "role_labels": ip_manager.role_label_map(db),
            "can_view_ips": can_view_ips,
            "saved": saved,
            "can_edit": permissions.has_permission(user, "customers", "write"),
        },
    )


@router.get("/agent/services", response_class=HTMLResponse)
async def agent_services(
    request: Request,
    q: str = "",
    service_type: str = "",
    pop_site_id: int = 0,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("services", "read")),
):
    return templates.TemplateResponse(
        "services.html",
        {
            "request": request,
            "services": services.search_services(
                db, q, service_type=service_type, pop_site_id=pop_site_id
            ),
            "q": q,
            "service_type": service_type,
            "pop_site_id": pop_site_id,
            "pop_sites": popsites.popsite_options(db),
            "service_types": services.service_type_options(db),
            "can_edit": permissions.has_permission(user, "services", "write"),
        },
    )


@router.get("/agent/services/{sid}", response_class=HTMLResponse)
async def agent_service_detail(
    sid: int,
    request: Request,
    saved: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("services", "read")),
):
    service = db.get(Service, sid)
    if service is None:
        raise HTTPException(404)
    can_view_support = permissions.has_permission(user, "support", "read")
    support_tickets = (
        support_cases.previous_tickets(db, service.id, limit=100)
        if can_view_support
        else []
    )
    can_view_ips = permissions.has_permission(user, "ip_manager", "read")
    service_ip_assignments = (
        ip_manager.service_assignments(db, service.id) if can_view_ips else []
    )
    service_ip_ranges = (
        ip_manager.service_ranges(db, service.id) if can_view_ips else []
    )
    service_ip_subnets = (
        ip_manager.service_subnets(db, service.id) if can_view_ips else []
    )
    service_ip_groups = (
        ip_manager.service_ip_groups(db, service.id)
        if can_view_ips
        else {"public_ips": [], "private_roles": {}}
    )
    return templates.TemplateResponse(
        "service_detail.html",
        {
            "request": request,
            "service": service,
            "support_tickets": support_tickets,
            "can_view_support": can_view_support,
            "service_ip_assignments": service_ip_assignments,
            "service_ip_ranges": service_ip_ranges,
            "service_ip_subnets": service_ip_subnets,
            "service_ip_groups": service_ip_groups,
            "role_labels": ip_manager.role_label_map(db),
            "can_view_ips": can_view_ips,
            "saved": saved,
            "can_edit": permissions.has_permission(user, "services", "write"),
        },
    )
