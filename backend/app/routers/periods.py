"""Periods (SPEC §6, §8: GET/POST/PUT /periods, close/reopen admin)."""
from __future__ import annotations

import calendar

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_principal, require_admin, require_worker
from ..db import get_session
from ..models import Period, Town
from ..schemas import PeriodIn, PeriodOut
from .helpers import audit

router = APIRouter(prefix="/periods", tags=["periods"])


async def _resolve_town(session: AsyncSession, town: str | int) -> Town:
    if isinstance(town, int):
        t = (await session.execute(select(Town).where(Town.id == town))).scalar_one_or_none()
    else:
        t = (await session.execute(select(Town).where(Town.name == town))).scalar_one_or_none()
    if t is None:
        raise HTTPException(404, f"town not found: {town}")
    return t


@router.get("", response_model=list[PeriodOut])
async def list_periods(town: str | None = Query(None), session: AsyncSession = Depends(get_session)):
    q = select(Period)
    if town:
        t = await _resolve_town(session, town)
        q = q.where(Period.town_id == t.id)
    r = await session.execute(q.order_by(Period.year.desc(), Period.month.desc()))
    return r.scalars().all()


@router.post("", response_model=PeriodOut, dependencies=[Depends(require_admin())])
async def create_period(body: PeriodIn, session: AsyncSession = Depends(get_session),
                        principal=Depends(get_principal)):
    t = await _resolve_town(session, body.town_id)
    p = Period(town_id=t.id, year=body.year, month=body.month,
              label=body.label or f"{body.year}-{body.month:02d}")
    session.add(p)
    await session.commit()
    await session.refresh(p)
    await audit(session, actor_sub=principal.sub, actor_name=principal.username,
                event="period.create", detail={"period_id": p.id, "town": t.name,
                "year": p.year, "month": p.month})
    return p


@router.put("/{period_id}", response_model=PeriodOut, dependencies=[Depends(require_admin())])
async def update_period(period_id: int, body: PeriodIn, session: AsyncSession = Depends(get_session)):
    p = (await session.execute(select(Period).where(Period.id == period_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, "period not found")
    p.label = body.label or p.label
    await session.commit()
    await session.refresh(p)
    return p


@router.post("/{period_id}/close", dependencies=[Depends(require_admin())])
async def close_period(period_id: int, session: AsyncSession = Depends(get_session),
                       principal=Depends(get_principal)):
    p = (await session.execute(select(Period).where(Period.id == period_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, "period not found")
    p.status = "closed"
    await session.commit()
    await audit(session, actor_sub=principal.sub, actor_name=principal.username,
                event="period.close", detail={"period_id": p.id})
    return {"id": p.id, "status": p.status}


@router.post("/{period_id}/reopen", dependencies=[Depends(require_admin())])
async def reopen_period(period_id: int, session: AsyncSession = Depends(get_session),
                        principal=Depends(get_principal)):
    p = (await session.execute(select(Period).where(Period.id == period_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, "period not found")
    p.status = "open"
    await session.commit()
    await audit(session, actor_sub=principal.sub, actor_name=principal.username,
                event="period.reopen", detail={"period_id": p.id})
    return {"id": p.id, "status": p.status}
