"""Supplies CRUD (SPEC §8: GET/POST/PUT/DELETE /supplies?period=)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_principal, require_worker
from ..db import get_session
from ..models import Supply
from ..schemas import SupplyIn, SupplyOut

router = APIRouter(prefix="/supplies", tags=["supplies"])


@router.get("", response_model=list[SupplyOut])
async def list_supplies(period: int | None = Query(None), session: AsyncSession = Depends(get_session)):
    q = select(Supply)
    if period:
        q = q.where(Supply.period_id == period)
    r = await session.execute(q.order_by(Supply.delivered_on.desc()))
    return r.scalars().all()


@router.post("", response_model=SupplyOut, dependencies=[Depends(require_worker())])
async def create_supply(body: SupplyIn, session: AsyncSession = Depends(get_session)):
    from ..models import Settings, Supplier
    # derive milk_litres / butter_fat_kg / snf_kg from the supplier's town settings
    sup = (await session.execute(select(Supplier).where(Supplier.id == body.supplier_id))).scalar_one_or_none()
    if sup:
        st = (await session.execute(select(Settings).where(Settings.town_id == sup.town_id))).scalar_one_or_none()
        ktl = float(st.kg_to_litres) if st else 0.972762618
    else:
        ktl = 0.972762618
    data = body.model_dump()
    data["milk_litres"] = round(data["milk_kg"] * ktl, 3)
    if data.get("butter_fat_pct") is not None:
        data["butter_fat_kg"] = round(data["butter_fat_pct"] / 100 * data["milk_kg"], 3)
    if data.get("snf_pct") is not None:
        data["snf_kg"] = round(data["snf_pct"] / 100 * data["milk_kg"], 3)
    sup_row = Supply(**data)
    session.add(sup_row)
    await session.commit()
    await session.refresh(sup_row)
    return sup_row


@router.put("/{supply_id}", response_model=SupplyOut, dependencies=[Depends(require_worker())])
async def update_supply(supply_id: int, body: SupplyIn, session: AsyncSession = Depends(get_session)):
    row = (await session.execute(select(Supply).where(Supply.id == supply_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "supply not found")
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{supply_id}", dependencies=[Depends(require_worker())])
async def delete_supply(supply_id: int, session: AsyncSession = Depends(get_session)):
    row = (await session.execute(select(Supply).where(Supply.id == supply_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "supply not found")
    await session.delete(row)
    await session.commit()
    return {"deleted": supply_id}