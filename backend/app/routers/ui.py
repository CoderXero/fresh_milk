"""UI routes for server-rendered HTML (SPEC §11).

Server-rendered pages using Jinja2 templates. All pages require authentication.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select, func

from ..auth import Principal, get_principal, require_worker
from ..db import SessionLocal, get_session
from ..models import Period, Supplier, Supply, Bacteria, Adjustment, User, Town, Settings
from ..routers.auth import get_principal as auth_principal
from ..schemas import SupplierIn, SupplyIn, BacteriaIn

# Late import to avoid circular dependency (main.py imports ui.py)
_templates = None

def get_templates():
    global _templates
    if _templates is None:
        from ..main import templates as t
        _templates = t
    return _templates

router = APIRouter(tags=["ui"])


def require_auth(request: Request, principal: Principal | None = Depends(get_principal)) -> Principal | RedirectResponse:
    """Require authentication for UI pages.

    Returns the Principal when authenticated, or a RedirectResponse to the login
    page. Route handlers must check: if isinstance(result, RedirectResponse), return it.
    """
    if not principal:
        return RedirectResponse("/auth/login")
    return principal


# ── Dashboard ──────────────────────────────────────────────────────────────

@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Dashboard page with current period summary and quick links."""
    principal = await get_principal(request)
    if not principal:
        return RedirectResponse("/auth/login")

    async with SessionLocal() as session:
        period_q = select(Period).order_by(Period.year.desc(), Period.month.desc()).limit(1)
        period = (await session.execute(period_q)).scalar_one_or_none()

        # Supplier count
        sup_count = (await session.execute(select(func.count(Supplier.id)))).scalar() or 0

        # Supply count for current period
        supply_count = 0
        if period:
            sup_count_q = select(func.count(Supply.id)).where(Supply.period_id == period.id)
            supply_count = (await session.execute(sup_count_q)).scalar() or 0

        # Audit entries (admin only)
        audit_entries = []
        if principal.role == "admin":
            audit_q = select(Adjustment).order_by(Adjustment.created_at.desc()).limit(10)
            audit_entries = (await session.execute(audit_q)).scalars().all()

    return get_templates().TemplateResponse(request, "dashboard.html", {
        "request": request,
        "user": principal,
        "period": period,
        "supplier_count": sup_count,
        "supply_count": supply_count,
        "audit_entries": audit_entries,
    })


# ── Suppliers ──────────────────────────────────────────────────────────────

@router.get("/suppliers", response_class=HTMLResponse)
async def suppliers_list(request: Request, principal: Principal | RedirectResponse = Depends(require_auth)):
    """List all suppliers."""
    if isinstance(principal, RedirectResponse):
        return principal
    async with SessionLocal() as session:
        q = select(Supplier).order_by(Supplier.farm_name)
        suppliers = (await session.execute(q)).scalars().all()

        # Attach town name for display
        town_map = {}
        towns = (await session.execute(select(Town))).scalars().all()
        for t in towns:
            town_map[t.id] = t.name

    supplier_list = []
    for s in suppliers:
        supplier_list.append({
            "id": s.id,
            "farm_name": s.farm_name,
            "contact": s.contact,
            "phone_number": s.phone_number,
            "town_name": town_map.get(s.town_id, ""),
            "monthly_delivery_limit": s.monthly_delivery_limit,
        })

    return get_templates().TemplateResponse(request, "suppliers/list.html", {
        "request": request,
        "user": principal,
        "suppliers": supplier_list,
    })


@router.get("/suppliers/new", response_class=HTMLResponse)
async def supplier_new(request: Request, principal: Principal | RedirectResponse = Depends(require_auth)):
    if isinstance(principal, RedirectResponse):
        return principal
    """New supplier form."""
    async with SessionLocal() as session:
        towns = (await session.execute(select(Town).order_by(Town.name))).scalars().all()

    return get_templates().TemplateResponse(request, "suppliers/form.html", {
        "request": request,
        "user": principal,
        "towns": towns,
        "supplier": None,
    })


@router.get("/suppliers/{supplier_id}", response_class=HTMLResponse)
async def supplier_detail(request: Request, supplier_id: int, principal: Principal | RedirectResponse = Depends(require_auth)):
    if isinstance(principal, RedirectResponse):
        return principal
    """Supplier detail view."""
    async with SessionLocal() as session:
        s = (await session.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
        if not s:
            raise HTTPException(404, "Supplier not found")

        town = (await session.execute(select(Town).where(Town.id == s.town_id))).scalar_one_or_none()

    return get_templates().TemplateResponse(request, "suppliers/detail.html", {
        "request": request,
        "user": principal,
        "supplier": s,
        "town": town,
    })


@router.get("/suppliers/{supplier_id}/edit", response_class=HTMLResponse)
async def supplier_edit(request: Request, supplier_id: int, principal: Principal | RedirectResponse = Depends(require_auth)):
    if isinstance(principal, RedirectResponse):
        return principal
    """Edit supplier form."""
    async with SessionLocal() as session:
        s = (await session.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
        if not s:
            raise HTTPException(404, "Supplier not found")
        towns = (await session.execute(select(Town).order_by(Town.name))).scalars().all()

    return get_templates().TemplateResponse(request, "suppliers/form.html", {
        "request": request,
        "user": principal,
        "towns": towns,
        "supplier": s,
    })


@router.post("/suppliers/{supplier_id}/edit")
async def supplier_update(request: Request, supplier_id: int, principal: Principal = Depends(require_worker())):
    """Handle supplier edit form submission."""
    form = await request.form()
    async with SessionLocal() as session:
        s = (await session.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
        if not s:
            raise HTTPException(404, "Supplier not found")

        s.farm_name = form.get("farm_name", s.farm_name)
        s.contact = form.get("contact", s.contact)
        s.phone_number = form.get("phone_number", s.phone_number)
        s.bank_account = form.get("bank_account", s.bank_account)
        s.bank_name = form.get("bank_name", s.bank_name)
        s.bank_branch = form.get("bank_branch", s.bank_branch)
        s.transport_rate_per_litre = Decimal(form.get("transport_rate_per_litre") or 0)
        s.monthly_delivery_limit = int(form.get("monthly_delivery_limit") or 0)

        await session.commit()

    return RedirectResponse(f"/suppliers/{supplier_id}", status_code=303)


# ── Supplies ───────────────────────────────────────────────────────────────

@router.get("/supplies", response_class=HTMLResponse)
async def supplies_list(request: Request, principal: Principal | RedirectResponse = Depends(require_auth), period: int | None = None):
    """List deliveries for the current period."""
    async with SessionLocal() as session:
        if not period:
            period_row = (await session.execute(
            select(Period).order_by(Period.year.desc(), Period.month.desc()).limit(1)
        )).scalar_one_or_none()
            period = period_row.id if period_row else None

        q = select(Supply)
        if period:
            q = q.where(Supply.period_id == period)
        supplies = (await session.execute(q.order_by(Supply.delivered_on.desc()).limit(100))).scalars().all()

        supplier_map = {}
        suppliers = (await session.execute(select(Supplier))).scalars().all()
        for s in suppliers:
            supplier_map[s.id] = s.farm_name

    supply_list = []
    for sup in supplies:
        supply_list.append({
            "id": sup.id,
            "delivered_on": sup.delivered_on,
            "supplier_name": supplier_map.get(sup.supplier_id, ""),
            "receipt_number": sup.receipt_number,
            "milk_kg": sup.milk_kg,
            "butter_fat_pct": sup.butter_fat_pct,
            "snf_pct": sup.snf_pct,
        })

    return get_templates().TemplateResponse(request, "supplies/list.html", {
        "request": request,
        "user": principal,
        "supplies": supply_list,
    })


@router.get("/supplies/new", response_class=HTMLResponse)
async def supply_new(request: Request, principal: Principal | RedirectResponse = Depends(require_auth)):
    if isinstance(principal, RedirectResponse):
        return principal
    """New supply form."""
    async with SessionLocal() as session:
        suppliers = (await session.execute(select(Supplier).order_by(Supplier.farm_name))).scalars().all()

    return get_templates().TemplateResponse(request, "supplies/form.html", {
        "request": request,
        "user": principal,
        "suppliers": suppliers,
        "supply": None,
    })


@router.get("/supplies/{supply_id}/edit", response_class=HTMLResponse)
async def supply_edit(request: Request, supply_id: int, principal: Principal | RedirectResponse = Depends(require_auth)):
    if isinstance(principal, RedirectResponse):
        return principal
    """Edit supply form."""
    async with SessionLocal() as session:
        sup = (await session.execute(select(Supply).where(Supply.id == supply_id))).scalar_one_or_none()
        if not sup:
            raise HTTPException(404, "Supply not found")
        suppliers = (await session.execute(select(Supplier).order_by(Supplier.farm_name))).scalars().all()

    return get_templates().TemplateResponse(request, "supplies/form.html", {
        "request": request,
        "user": principal,
        "suppliers": suppliers,
        "supply": sup,
    })


@router.post("/supplies/{supply_id}/edit")
async def supply_update(request: Request, supply_id: int, principal: Principal = Depends(require_worker())):
    """Handle supply edit form submission."""
    form = await request.form()
    async with SessionLocal() as session:
        sup = (await session.execute(select(Supply).where(Supply.id == supply_id))).scalar_one_or_none()
        if not sup:
            raise HTTPException(404, "Supply not found")

        sup.receipt_number = form.get("receipt_number", sup.receipt_number)
        sup.milk_kg = Decimal(form.get("milk_kg") or 0)
        sup.butter_fat_pct = Decimal(form.get("butter_fat_pct") or 0)
        sup.snf_pct = Decimal(form.get("snf_pct") or 0)

        await session.commit()

    return RedirectResponse("/supplies", status_code=303)


# ── Bacteria ────────────────────────────────────────────────────────────────

@router.get("/bacteria", response_class=HTMLResponse)
async def bacteria_list(request: Request, principal: Principal | RedirectResponse = Depends(require_auth), period: int | None = None):
    if isinstance(principal, RedirectResponse):
        return principal
    """List bacteria readings for the current period."""
    async with SessionLocal() as session:
        if not period:
            period_row = (await session.execute(
                select(Period).order_by(Period.year.desc(), Period.month.desc()).limit(1)
            )).scalar_one_or_none()
            period = period_row.id if period_row else None

        q = select(Bacteria)
        if period:
            q = q.where(Bacteria.period_id == period)
        bacteria = (await session.execute(q.order_by(Bacteria.supplier_id))).scalars().all()

        supplier_map = {}
        suppliers = (await session.execute(select(Supplier))).scalars().all()
        for s in suppliers:
            supplier_map[s.id] = s.farm_name

    bacteria_list = []
    for b in bacteria:
        bacteria_list.append({
            "id": b.id,
            "supplier_name": supplier_map.get(b.supplier_id, ""),
            "reading_1": b.reading_1,
            "reading_2": b.reading_2,
            "reading_3": b.reading_3,
            "reading_4": b.reading_4,
            "geo_mean": b.geo_mean,
            "grade": b.grade,
        })

    return get_templates().TemplateResponse(request, "bacteria/list.html", {
        "request": request,
        "user": principal,
        "bacteria": bacteria_list,
    })


# ── Adjustments ────────────────────────────────────────────────────────────

@router.get("/adjustments", response_class=HTMLResponse)
async def adjustments_page(request: Request, principal: Principal | RedirectResponse = Depends(require_auth)):
    """Adjustments ledger: list + add form (SPEC §8 /adjustments)."""
    if isinstance(principal, RedirectResponse):
        return principal
    async with SessionLocal() as session:
        adjustments = (await session.execute(
            select(Adjustment).order_by(Adjustment.created_at.desc())
        )).scalars().all()
        sup_map = {s.id: s.farm_name for s in (await session.execute(select(Supplier))).scalars().all()}
        per_map = {p.id: (p.label or f"{p.year}-{p.month:02d}")
                   for p in (await session.execute(select(Period))).scalars().all()}
        suppliers = (await session.execute(select(Supplier).order_by(Supplier.farm_name))).scalars().all()
        periods = (await session.execute(
            select(Period).order_by(Period.year.desc(), Period.month.desc())
        )).scalars().all()

    rows = [{
        "id": a.id,
        "supplier": sup_map.get(a.supplier_id, ""),
        "period": per_map.get(a.period_id, ""),
        "kind": a.kind,
        "description": a.description or "",
        "amount": float(a.amount),
    } for a in adjustments]

    return get_templates().TemplateResponse(request, "adjustments/index.html", {
        "request": request,
        "user": principal,
        "adjustments": rows,
        "suppliers": suppliers,
        "periods": periods,
    })


@router.post("/adjustments/new")
async def adjustment_create(request: Request, principal: Principal | RedirectResponse = Depends(require_auth)):
    """Create an adjustment from the UI form (form-encoded, not JSON)."""
    if isinstance(principal, RedirectResponse):
        return principal
    form = await request.form()
    async with SessionLocal() as session:
        period_id = int(form.get("period_id") or 0)
        if not period_id:
            latest = (await session.execute(
                select(Period).order_by(Period.year.desc(), Period.month.desc()).limit(1)
            )).scalar_one_or_none()
            period_id = latest.id if latest else 0
        row = Adjustment(
            period_id=period_id,
            supplier_id=int(form.get("supplier_id") or 0),
            kind=form.get("kind") or "manual",
            description=form.get("description") or None,
            amount=float(form.get("amount") or 0),
        )
        session.add(row)
        await session.commit()
    return RedirectResponse("/adjustments", status_code=303)


@router.post("/adjustments/{adjustment_id}/delete")
async def adjustment_delete(request: Request, adjustment_id: int,
                            principal: Principal | RedirectResponse = Depends(require_auth)):
    if isinstance(principal, RedirectResponse):
        return principal
    async with SessionLocal() as session:
        row = (await session.execute(
            select(Adjustment).where(Adjustment.id == adjustment_id)
        )).scalar_one_or_none()
        if row is not None:
            await session.delete(row)
            await session.commit()
    return RedirectResponse("/adjustments", status_code=303)


# ── Reports ─────────────────────────────────────────────────────────────────

# slug -> (title, description, function name in routers/reports.py)
REPORT_CATALOG = [
    ("statement", "Milk Statement", "Full legacy payment calculation per supplier", "statement"),
    ("management-summary", "Management Summary", "Totals across all suppliers for the period", "management_summary"),
    ("average-prices", "Average Prices", "Average and premium price per supplier", "average_prices"),
    ("bacteria", "Bacteria / GeoMean", "Bacterial counts and geometric mean", "bacteria"),
    ("deductions", "Deductions", "Union, manual and transport deductions plus surplus", "deductions"),
    ("transport", "Transport Levy", "Transport rate and deduction per supplier", "transport"),
    ("union-deductions", "Union Deductions", "Union deduction per supplier", "union_deductions"),
    ("adjustments", "Additions / Deductions", "Manual adjustments ledger", "adjustments_report"),
    ("deliveries", "Milk Delivery", "Deliveries recorded for the period", "deliveries"),
    ("daily-deliveries", "Daily Deliveries", "Deliveries grouped by day", "daily_deliveries"),
    ("daily-intake", "Daily Intake", "Total litres received per day", "daily_intake"),
    ("farmers", "Farmer's Listing", "All farmers with contact details", "farmers"),
    ("bank-details", "Bank Account Details", "Bank accounts per supplier", "bank_details"),
    ("premier", "Premier Accounting", "Suppliers with volume over one litre", "premier"),
]


@router.get("/reports", response_class=HTMLResponse)
async def reports_page(request: Request, report: str | None = None,
                      principal: Principal | RedirectResponse = Depends(require_auth)):
    """Reports hub: catalog of all reports, or a single rendered report.

    Each report is rendered server-side by calling the JSON report function
    directly (no internal HTTP hop), then flattened into a table.
    """
    if isinstance(principal, RedirectResponse):
        return principal

    if report is None:
        return get_templates().TemplateResponse(request, "reports/index.html", {
            "request": request,
            "user": principal,
            "catalog": REPORT_CATALOG,
        })

    entry = next((e for e in REPORT_CATALOG if e[0] == report), None)
    if entry is None:
        raise HTTPException(404, "unknown report")

    from ..routers import reports as api
    import inspect

    fn = getattr(api, entry[3], None)
    rows: list[dict] = []
    label = entry[1]
    error = None

    if fn is not None:
        async with SessionLocal() as session:
            sig = inspect.signature(fn)
            kwargs = {"session": session}
            if "period" in sig.parameters:
                kwargs["period"] = None
            if "town" in sig.parameters:
                kwargs["town"] = None
            if "date" in sig.parameters:
                kwargs["date"] = None
            data = await fn(**kwargs)

        if isinstance(data, dict) and "rows" in data:
            rows = data["rows"]
            if data.get("label"):
                label = data["label"]
        elif isinstance(data, list):
            rows = data
        elif isinstance(data, dict) and "error" in data:
            error = data["error"]
        elif isinstance(data, dict):
            rows = [data]

    columns = list(rows[0].keys()) if rows else []
    return get_templates().TemplateResponse(request, "reports/report.html", {
        "request": request,
        "user": principal,
        "report": report,
        "title": entry[1],
        "description": entry[2],
        "rows": rows,
        "columns": columns,
        "error": error,
    })