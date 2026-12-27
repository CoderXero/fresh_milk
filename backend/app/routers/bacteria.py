"""Bacteria CRUD (SPEC §8: GET/POST/PUT/DELETE /bacteria?period=)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_worker
from ..db import get_session
from ..grades import geometric_mean, get_grade
from ..models import Bacteria, Settings
from ..schemas import BacteriaIn, BacteriaOut

router = APIRouter(prefix="/bacteria", tags=["bacteria"])


@router.get("", response_model=list[BacteriaOut])
async def list_bacteria(period: int | None = Query(None), session: AsyncSession = Depends(get_session)):
    q = select(Bacteria)
    if period:
        q = q.where(Bacteria.period_id == period)
    r = await session.execute(q.order_by(Bacteria.supplier_id))
    return r.scalars().all()


@router.post("", response_model=BacteriaOut, dependencies=[Depends(require_worker())])
async def create_bacteria(body: BacteriaIn, session: AsyncSession = Depends(get_session)):
    # derive geo_mean + grade from the town settings
    from ..models import Supplier
    sup = (await session.execute(select(Supplier).where(Supplier.id == body.supplier_id))).scalar_one_or_none()
    settings_row = None
    if sup:
        settings_row = (await session.execute(
            select(Settings).where(Settings.town_id == sup.town_id))).scalar_one_or_none()

    readings = [body.reading_1, body.reading_2, body.reading_3, body.reading_4]
    geo = geometric_mean([r for r in readings if r])
    grade = get_grade(geo, settings_row) if (settings_row and geo) else None

    row = Bacteria(**body.model_dump(), geo_mean=round(geo, 2) if geo else None, grade=grade)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


@router.put("/{bacteria_id}", response_model=BacteriaOut, dependencies=[Depends(require_worker())])
async def update_bacteria(bacteria_id: int, body: BacteriaIn, session: AsyncSession = Depends(get_session)):
    row = (await session.execute(select(Bacteria).where(Bacteria.id == bacteria_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "bacteria record not found")
    readings = [body.reading_1, body.reading_2, body.reading_3, body.reading_4]
    geo = geometric_mean([r for r in readings if r])
    from ..models import Supplier
    sup = (await session.execute(select(Supplier).where(Supplier.id == body.supplier_id))).scalar_one_or_none()
    settings_row = None
    if sup:
        settings_row = (await session.execute(
            select(Settings).where(Settings.town_id == sup.town_id))).scalar_one_or_none()
    grade = get_grade(geo, settings_row) if (settings_row and geo) else None

    for k, v in body.model_dump().items():
        setattr(row, k, v)
    row.geo_mean = round(geo, 2) if geo else None
    row.grade = grade
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{bacteria_id}", dependencies=[Depends(require_worker())])
async def delete_bacteria(bacteria_id: int, session: AsyncSession = Depends(get_session)):
    row = (await session.execute(select(Bacteria).where(Bacteria.id == bacteria_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "bacteria record not found")
    await session.delete(row)
    await session.commit()
    return {"deleted": bacteria_id}