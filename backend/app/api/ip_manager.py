"""مسیرهای ماژول مدیریت IP: رنج‌ها، لیست IPها و اختصاص به مشتری و سرویس."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..core import ip_manager, permissions
from ..database import get_db
from ..models import Customer, Employee, IPAssignment, IPGroup, IPRange
from .common import require_permission, templates

router = APIRouter()


def _to_int(value, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _customers(db: Session) -> list[Customer]:
    return db.query(Customer).order_by(Customer.code).limit(3000).all()


def _redirect(url: str, error: str = "", saved: str = "") -> RedirectResponse:
    if error:
        return RedirectResponse(f"{url}?error={quote(error)}", status_code=303)
    if saved:
        return RedirectResponse(f"{url}?saved=1", status_code=303)
    return RedirectResponse(url, status_code=303)


def _range_redirect(rid: int, error: str = "", saved: str = "") -> RedirectResponse:
    return _redirect(f"/ip-manager/ranges/{rid}", error=error, saved=saved)


@router.get("/ip-manager", response_class=HTMLResponse)
async def ip_range_list(
    request: Request,
    q: str = "",
    group: str = "",
    saved: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "read")),
):
    group = (group or "").strip()
    ranges = ip_manager.search_ranges(db, q, group)
    rows = [
        {"range": row, "stats": ip_manager.range_summary(db, row)} for row in ranges
    ]
    totals = {
        "ranges": len(rows),
        "usable": sum(row["stats"]["usable"] for row in rows),
        "assigned": sum(row["stats"]["assigned"] for row in rows),
        "free": sum(row["stats"]["free"] for row in rows),
    }
    can_write = permissions.has_permission(user, "ip_manager", "write")
    return templates.TemplateResponse(
        "ip_ranges.html",
        {
            "request": request,
            "rows": rows,
            "sections": ip_manager.grouped_ranges(db, q, group),
            "groups": ip_manager.list_groups(db),
            "group_options": ip_manager.group_options(db),
            "group_filter": group,
            "totals": totals,
            "q": q,
            "customers": _customers(db) if can_write else [],
            "customer_services": ip_manager.customer_services_payload(db)
            if can_write
            else {},
            "can_write": can_write,
            "saved": saved,
            "error": error,
        },
    )


@router.post("/ip-manager/groups")
async def ip_group_create(
    name: str = Form(""),
    description: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "write")),
):
    try:
        ip_manager.create_group(db, name, description)
    except ValueError as exc:
        return _redirect("/ip-manager", error=str(exc))
    return _redirect("/ip-manager", saved="1")


@router.post("/ip-manager/groups/{gid}")
async def ip_group_update(
    gid: int,
    name: str = Form(""),
    description: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "write")),
):
    group = db.get(IPGroup, gid)
    if group is None:
        raise HTTPException(404)
    try:
        ip_manager.update_group(db, group, name, description)
    except ValueError as exc:
        return _redirect("/ip-manager", error=str(exc))
    return _redirect(f"/ip-manager?group={gid}", saved="1")


@router.post("/ip-manager/groups/{gid}/delete")
async def ip_group_delete(
    gid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "write")),
):
    group = db.get(IPGroup, gid)
    if group is None:
        raise HTTPException(404)
    try:
        ip_manager.delete_group(db, group)
    except ValueError as exc:
        return _redirect(f"/ip-manager?group={gid}", error=str(exc))
    return _redirect("/ip-manager", saved="1")


@router.post("/ip-manager/ranges")
async def ip_range_create(
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "write")),
):
    form = await request.form()
    try:
        created = ip_manager.create_ranges(
            db,
            str(form.get("ranges", "")),
            customer_id=_to_int(form.get("customer_id")),
            notes=str(form.get("notes", "")),
            group_id=_to_int(form.get("group_id")),
            service_id=_to_int(form.get("service_id")),
        )
    except ValueError as exc:
        return _redirect("/ip-manager", error=str(exc))
    if len(created) == 1:
        return _range_redirect(created[0].id, saved="1")
    return _redirect("/ip-manager", saved="1")


@router.get("/ip-manager/ranges/{rid}", response_class=HTMLResponse)
async def ip_range_detail(
    rid: int,
    request: Request,
    status: str = "all",
    q: str = "",
    page: int = 1,
    saved: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "read")),
):
    row = db.get(IPRange, rid)
    if row is None:
        raise HTTPException(404)
    if status not in ("all", "free", "assigned"):
        status = "all"
    stats = ip_manager.range_summary(db, row)
    listing = ip_manager.list_hosts(db, row, status=status, q=q, page=page)
    can_write = permissions.has_permission(user, "ip_manager", "write")
    return templates.TemplateResponse(
        "ip_range_detail.html",
        {
            "request": request,
            "range_row": row,
            "stats": stats,
            "listing": listing,
            "status_filter": status,
            "q": q,
            "customers": _customers(db) if can_write else [],
            "group_options": ip_manager.group_options(db) if can_write else [],
            "customer_services": ip_manager.customer_services_payload(db)
            if can_write
            else {},
            "roles": ip_manager.IP_ROLES,
            "can_write": can_write,
            "saved": saved,
            "error": error,
        },
    )


@router.post("/ip-manager/ranges/{rid}")
async def ip_range_update(
    rid: int,
    customer_id: int = Form(0),
    notes: str = Form(""),
    group_id: int = Form(0),
    service_id: int = Form(0),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "write")),
):
    row = db.get(IPRange, rid)
    if row is None:
        raise HTTPException(404)
    try:
        ip_manager.update_range(
            db,
            row,
            customer_id=customer_id,
            notes=notes,
            group_id=group_id,
            service_id=service_id,
        )
    except ValueError as exc:
        return _range_redirect(rid, error=str(exc))
    return _range_redirect(rid, saved="1")


@router.post("/ip-manager/ranges/{rid}/delete")
async def ip_range_delete(
    rid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "write")),
):
    row = db.get(IPRange, rid)
    if row is None:
        raise HTTPException(404)
    try:
        ip_manager.delete_range(db, row)
    except ValueError as exc:
        return _range_redirect(rid, error=str(exc))
    return _redirect("/ip-manager", saved="1")


@router.post("/ip-manager/ranges/{rid}/assign")
async def ip_range_assign(
    rid: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "write")),
):
    row = db.get(IPRange, rid)
    if row is None:
        raise HTTPException(404)
    form = await request.form()
    ips = [str(value) for value in form.getlist("ips")]
    try:
        ip_manager.assign_ips(
            db,
            row,
            ips,
            customer_id=_to_int(form.get("customer_id")),
            service_id=_to_int(form.get("service_id")),
            role=str(form.get("role", "")),
            note=str(form.get("note", "")),
        )
    except ValueError as exc:
        return _range_redirect(rid, error=str(exc))
    return _range_redirect(rid, saved="1")


@router.post("/ip-manager/assignments/{aid}/role")
async def ip_assignment_role(
    aid: int,
    role: str = Form(""),
    note: str = Form(""),
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "write")),
):
    assignment = db.get(IPAssignment, aid)
    if assignment is None:
        raise HTTPException(404)
    rid = assignment.range_id
    try:
        ip_manager.update_assignment(db, assignment, role, note)
    except ValueError as exc:
        return _range_redirect(rid, error=str(exc))
    return _range_redirect(rid, saved="1")


@router.post("/ip-manager/assignments/{aid}/delete")
async def ip_assignment_delete(
    aid: int,
    db: Session = Depends(get_db),
    user: Employee = Depends(require_permission("ip_manager", "write")),
):
    assignment = db.get(IPAssignment, aid)
    if assignment is None:
        raise HTTPException(404)
    rid = assignment.range_id
    ip_manager.delete_assignment(db, assignment)
    return _range_redirect(rid, saved="1")
