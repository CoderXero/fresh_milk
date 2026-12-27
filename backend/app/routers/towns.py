"""Towns CRUD (SPEC §8: GET/POST/PUT/DELETE /towns)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_principal, require_worker
from ..db import get_session
from ..models import Town
from ..schemas import TownIn, TownOut

router = APIRouter(prefix="/towns", tags=["towns"])


@router.get("", response_model=list[TownOut])
async def list_towns(session: AsyncSession = Depends(get_session)):
    r = await session.execute(select(Town).order_by(Town.name))
    return r.scalars().all()


@router.post("", response_model=TownOut, dependencies=[Depends(require_worker())])
async def create_town(body: TownIn, session: AsyncSession = Depends(get_session)):
    t = Town(name=body.name)
    session.add(t)
    await session.commit()
    await session.refresh(t)
    return t


@router.put("/{town_id}", response_model=TownOut, dependencies=[Depends(require_worker())])
async def update_town(town_id: int, body: TownIn, session: AsyncSession = Depends(get_session)):
    t = (await session.execute(select(Town).where(Town.id == town_id))).scalar_one_or_none()
    if t is None:
        raise HTTPException(404, "town not found")
    t.name = body.name
    await session.commit()
    await session.refresh(t)
    return t


@router.delete("/{town_id}", dependencies=[Depends(require_worker())])
async def delete_town(town_id: int, session: AsyncSession = Depends(get_session)):
    t = (await session.execute(select(Town).where(Town.id == town_id))).scalar_one_or_none()
    if t is None:
        raise HTTPException(404, "town not found")
    await session.delete(t)
    await session.commit()
    return {"deleted": town_id}