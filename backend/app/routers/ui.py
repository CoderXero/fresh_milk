"""UI routes for server-rendered HTML (SPEC §11)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..auth import Principal, get_principal
from ..db import get_session
from ..models import Period, Supplier, Supply, Bacteria, Adjustment, User, Town
from ..routers.auth import get_principal as auth_principal
from sqlalchemy import select, func

router = APIRouter(tags=["ui"])


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, principal: Principal | None = Depends(get_principal)):
    """Dashboard page with current period summary and quick links."""
    if not principal:
        return RedirectResponse("/auth/login")

    from sqlalchemy.ext.asyncio import AsyncSession
    async with get_session() as session:
        # Current period (latest open, or first closed if none open)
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

    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "user": principal,
        "period": period,
        "supplier_count": sup_count,
        "supply_count": supply_count,
        "audit_entries": audit_entries,
    })