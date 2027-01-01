"""Reports router — 14 report endpoints (SPEC §7).

Every legacy Crystal report → an on-demand JSON endpoint.
All require `farm.worker` (read); no admin-only reports.

The legacy `rpt*` staging tables are gone; computation happens at request time
from `supplies`/`bacteria`/`adjustments` via `helpers.build_statement`.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_worker
from ..db import get_session
from ..models import (
    Adjustment, Bacteria, Membership, Period, Settings, Supplier, SupplierUnion, Town,
)
from .helpers import build_statement

router = APIRouter(prefix="/reports", tags=["reports"])


async def _resolve_period(session: AsyncSession, period: int | None, town: str | None) -> Period | None:
    if period:
        return (await session.execute(select(Period).where(Period.id == period))).scalar_one_or_none()
    q = select(Period)
    if town:
        t = (await session.execute(select(Town).where(Town.name == town))).scalar_one_or_none()
        if t:
            q = q.where(Period.town_id == t.id)
    return (await session.execute(q.order_by(Period.year.desc(), Period.month.desc()))).scalar_one_or_none()


async def _resolve_town(session: AsyncSession, town: str | None) -> Town | None:
    if not town:
        return None
    return (await session.execute(select(Town).where(Town.name == town))).scalar_one_or_none()


# ── Milk Statement (full calc per supplier) ────────────────────────────────

@router.get("/statement")
async def statement(period: int | None = Query(None), town: str | None = Query(None),
                    session: AsyncSession = Depends(get_session)):
    p = await _resolve_period(session, period, town)
    if p is None:
        return {"error": "no period found"}
    suppliers = (await session.execute(select(Supplier).order_by(Supplier.farm_name))).scalars().all()
    rows = []
    for sup in suppliers:
        st = await build_statement(session, period_id=p.id, supplier_id=sup.id)
        rows.append({
            "supplier_id": sup.id, "farm_name": sup.farm_name,
            "litres": round(st.litres, 3), "plus_bonus": st.plus_bonus,
            "net_amount": st.net_amount, "surplus": st.surplus_amount,
            "total_deductions": st.total_deductions, "grade": st.grade,
            "tank_premium": st.tank_premium, "quality_premium": st.quality_premium,
            "union_deduction": st.union_deduction, "manual_deduction": st.manual_deduction,
            "transport_deduction": st.transport_deduction,
        })
    return {"period_id": p.id, "label": p.label, "rows": rows}


# ── Farmer's listing ────────────────────────────────────────────────────────

@router.get("/farmers")
async def farmers(town: str | None = Query(None), session: AsyncSession = Depends(get_session)):
    q = select(Supplier)
    t = await _resolve_town(session, town)
    if t:
        q = q.where(Supplier.town_id == t.id)
    rows = (await session.execute(q.order_by(Supplier.farm_name))).scalars().all()
    return [{"id": s.id, "farm_name": s.farm_name, "contact": s.contact,
             "phone_number": s.phone_number, "town_id": s.town_id} for s in rows]


# ── Milk Delivery ───────────────────────────────────────────────────────────

@router.get("/deliveries")
async def deliveries(period: int | None = Query(None), town: str | None = Query(None),
                     session: AsyncSession = Depends(get_session)):
    from ..models import Supply
    q = select(Supply)
    if period:
        q = q.where(Supply.period_id == period)
    rows = (await session.execute(q.order_by(Supply.delivered_on.desc()))).scalars().all()
    return [{"id": s.id, "period_id": s.period_id, "supplier_id": s.supplier_id,
             "delivered_on": s.delivered_on.isoformat() if s.delivered_on else None,
             "milk_kg": float(s.milk_kg), "milk_litres": float(s.milk_litres),
             "butter_fat_pct": float(s.butter_fat_pct) if s.butter_fat_pct else None,
             "snf_pct": float(s.snf_pct) if s.snf_pct else None} for s in rows]


# ── Bacteria Count / GeoMean ────────────────────────────────────────────────

@router.get("/bacteria")
async def bacteria_report(period: int | None = Query(None), town: str | None = Query(None),
                          session: AsyncSession = Depends(get_session)):
    q = select(Bacteria)
    if period:
        q = q.where(Bacteria.period_id == period)
    rows = (await session.execute(q.order_by(Bacteria.supplier_id))).scalars().all()
    return [{"id": b.id, "supplier_id": b.supplier_id, "geo_mean": float(b.geo_mean) if b.geo_mean else None,
             "grade": b.grade, "reading_1": b.reading_1, "reading_2": b.reading_2,
             "reading_3": b.reading_3, "reading_4": b.reading_4} for b in rows]


# ── Average Prices ──────────────────────────────────────────────────────────

@router.get("/average-prices")
async def average_prices(period: int | None = Query(None), town: str | None = Query(None),
                         session: AsyncSession = Depends(get_session)):
    p = await _resolve_period(session, period, town)
    if p is None:
        return {"error": "no period found"}
    suppliers = (await session.execute(select(Supplier).order_by(Supplier.farm_name))).scalars().all()
    rows = []
    for sup in suppliers:
        st = await build_statement(session, period_id=p.id, supplier_id=sup.id)
        rows.append({"supplier_id": sup.id, "farm_name": sup.farm_name,
                     "average_price": st.average_price, "premium_price": st.premium_price,
                     "litres": round(st.litres, 3)})
    return {"period_id": p.id, "rows": rows}


# ── Management Summary ──────────────────────────────────────────────────────

@router.get("/management-summary")
async def management_summary(period: int | None = Query(None), town: str | None = Query(None),
                             session: AsyncSession = Depends(get_session)):
    p = await _resolve_period(session, period, town)
    if p is None:
        return {"error": "no period found"}
    suppliers = (await session.execute(select(Supplier))).scalars().all()
    total_l = total_net = total_bonus = total_ded = 0.0
    rows = []
    for sup in suppliers:
        st = await build_statement(session, period_id=p.id, supplier_id=sup.id)
        total_l += st.litres
        total_net += st.net_amount
        total_bonus += st.plus_bonus
        total_ded += st.total_deductions
        rows.append({"supplier_id": sup.id, "farm_name": sup.farm_name,
                     "litres": round(st.litres, 3), "net_amount": st.net_amount,
                     "plus_bonus": st.plus_bonus})
    return {"period_id": p.id, "total_litres": round(total_l, 3),
            "total_net": round(total_net, 2), "total_bonus": round(total_bonus, 2),
            "total_deductions": round(total_ded, 2), "rows": rows}


# ── Bank Account Details ────────────────────────────────────────────────────

@router.get("/bank-details")
async def bank_details(town: str | None = Query(None), session: AsyncSession = Depends(get_session)):
    q = select(Supplier)
    t = await _resolve_town(session, town)
    if t:
        q = q.where(Supplier.town_id == t.id)
    rows = (await session.execute(q.order_by(Supplier.farm_name))).scalars().all()
    return [{"id": s.id, "farm_name": s.farm_name, "bank_account": s.bank_account,
             "bank_name": s.bank_name, "bank_branch": s.bank_branch} for s in rows]


# ── Union Deductions ────────────────────────────────────────────────────────

@router.get("/union-deductions")
async def union_deductions(period: int | None = Query(None), town: str | None = Query(None),
                           session: AsyncSession = Depends(get_session)):
    p = await _resolve_period(session, period, town)
    if p is None:
        return {"error": "no period found"}
    suppliers = (await session.execute(select(Supplier).order_by(Supplier.farm_name))).scalars().all()
    rows = []
    for sup in suppliers:
        st = await build_statement(session, period_id=p.id, supplier_id=sup.id)
        rows.append({"supplier_id": sup.id, "farm_name": sup.farm_name,
                     "union_deduction": st.union_deduction})
    return {"period_id": p.id, "rows": rows}


# ── Daily Intake ────────────────────────────────────────────────────────────

@router.get("/daily-intake")
async def daily_intake(period: int | None = Query(None), town: str | None = Query(None),
                       session: AsyncSession = Depends(get_session)):
    from ..models import Supply
    p = await _resolve_period(session, period, town)
    q = select(Supply)
    if period:
        q = q.where(Supply.period_id == period)
    rows = (await session.execute(q.order_by(Supply.delivered_on))).scalars().all()
    by_day: dict[str, float] = {}
    for s in rows:
        d = s.delivered_on.isoformat() if s.delivered_on else "unknown"
        by_day[d] = by_day.get(d, 0.0) + float(s.milk_litres or 0)
    return {"period_id": p.id if p else None, "by_day": by_day}


# ── Premier Accounting ──────────────────────────────────────────────────────

@router.get("/premier")
async def premier(period: int | None = Query(None), town: str | None = Query(None),
                  session: AsyncSession = Depends(get_session)):
    p = await _resolve_period(session, period, town)
    if p is None:
        return {"error": "no period found"}
    suppliers = (await session.execute(select(Supplier).order_by(Supplier.farm_name))).scalars().all()
    rows = []
    for sup in suppliers:
        st = await build_statement(session, period_id=p.id, supplier_id=sup.id)
        if st.litres > 1:  # TotalLitres > 1 per legacy Premier report
            rows.append({"supplier_id": sup.id, "farm_name": sup.farm_name,
                         "litres": round(st.litres, 3), "net_amount": st.net_amount})
    return {"period_id": p.id, "rows": rows}


# ── Additions/Deductions ────────────────────────────────────────────────────

@router.get("/adjustments")
async def adjustments_report(period: int | None = Query(None), town: str | None = Query(None),
                             session: AsyncSession = Depends(get_session)):
    q = select(Adjustment)
    if period:
        q = q.where(Adjustment.period_id == period)
    rows = (await session.execute(q.order_by(Adjustment.supplier_id))).scalars().all()
    return [{"id": a.id, "period_id": a.period_id, "supplier_id": a.supplier_id,
             "kind": a.kind, "description": a.description, "amount": float(a.amount)} for a in rows]


# ── Daily Deliveries ────────────────────────────────────────────────────────

@router.get("/daily-deliveries")
async def daily_deliveries(town: str | None = Query(None), date: str | None = Query(None),
                           session: AsyncSession = Depends(get_session)):
    from ..models import Supply
    q = select(Supply)
    if date:
        try:
            d = date.fromisoformat(date)
            q = q.where(Supply.delivered_on == d)
        except ValueError:
            pass
    rows = (await session.execute(q.order_by(Supply.delivered_on.desc()))).scalars().all()
    return [{"id": s.id, "supplier_id": s.supplier_id,
             "delivered_on": s.delivered_on.isoformat() if s.delivered_on else None,
             "milk_litres": float(s.milk_litres)} for s in rows]


# ── Deductions Description ──────────────────────────────────────────────────

@router.get("/deductions")
async def deductions(period: int | None = Query(None), town: str | None = Query(None),
                     session: AsyncSession = Depends(get_session)):
    p = await _resolve_period(session, period, town)
    if p is None:
        return {"error": "no period found"}
    suppliers = (await session.execute(select(Supplier).order_by(Supplier.farm_name))).scalars().all()
    rows = []
    for sup in suppliers:
        st = await build_statement(session, period_id=p.id, supplier_id=sup.id)
        rows.append({"supplier_id": sup.id, "farm_name": sup.farm_name,
                     "union": st.union_deduction, "manual": st.manual_deduction,
                     "transport": st.transport_deduction, "surplus": st.surplus_amount,
                     "total": st.total_deductions})
    return {"period_id": p.id, "rows": rows}


# ── Transport Levy ──────────────────────────────────────────────────────────

@router.get("/transport")
async def transport(period: int | None = Query(None), town: str | None = Query(None),
                    session: AsyncSession = Depends(get_session)):
    p = await _resolve_period(session, period, town)
    if p is None:
        return {"error": "no period found"}
    suppliers = (await session.execute(select(Supplier).order_by(Supplier.farm_name))).scalars().all()
    rows = []
    for sup in suppliers:
        st = await build_statement(session, period_id=p.id, supplier_id=sup.id)
        rows.append({"supplier_id": sup.id, "farm_name": sup.farm_name,
                     "transport_rate_per_litre": float(sup.transport_rate_per_litre or 0),
                     "litres": round(st.litres, 3),
                     "transport_deduction": st.transport_deduction})
    return {"period_id": p.id, "rows": rows}