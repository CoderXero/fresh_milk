"""Settings router (SPEC §8: GET/PUT /settings?town=)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_admin
from ..db import get_session
from ..models import Settings, Town
from ..schemas import SettingsIn, SettingsOut

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=list[SettingsOut])
async def list_settings(town: str | None = Query(None), session: AsyncSession = Depends(get_session)):
    q = select(Settings)
    if town:
        t = (await session.execute(select(Town).where(Town.name == town))).scalar_one_or_none()
        if t:
            q = q.where(Settings.town_id == t.id)
    r = await session.execute(q)
    return r.scalars().all()


@router.put("", response_model=SettingsOut, dependencies=[Depends(require_admin())])
async def upsert_settings(body: SettingsIn, session: AsyncSession = Depends(get_session)):
    existing = (await session.execute(
        select(Settings).where(Settings.town_id == body.town_id))).scalar_one_or_none()
    if existing:
        for k, v in body.model_dump().items():
            setattr(existing, k, v)
        await session.commit()
        await session.refresh(existing)
        return existing
    s = Settings(**body.model_dump())
    session.add(s)
    await session.commit()
    await session.refresh(s)
    return s