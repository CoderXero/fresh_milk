"""Memberships router (SPEC §8: GET/POST/DELETE /memberships)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_worker
from ..db import get_session
from ..models import Membership
from ..schemas import MembershipIn, MembershipOut

router = APIRouter(prefix="/memberships", tags=["memberships"])


@router.get("", response_model=list[MembershipOut])
async def list_memberships(session: AsyncSession = Depends(get_session)):
    r = await session.execute(select(Membership))
    return r.scalars().all()


@router.post("", response_model=MembershipOut, dependencies=[Depends(require_worker())])
async def create_membership(body: MembershipIn, session: AsyncSession = Depends(get_session)):
    m = Membership(supplier_id=body.supplier_id, union_id=body.union_id)
    session.add(m)
    await session.commit()
    await session.refresh(m)
    return m


@router.delete("/{membership_id}", dependencies=[Depends(require_worker())])
async def delete_membership(membership_id: int, session: AsyncSession = Depends(get_session)):
    m = (await session.execute(select(Membership).where(Membership.id == membership_id))).scalar_one_or_none()
    if m is None:
        raise HTTPException(404, "membership not found")
    await session.delete(m)
    await session.commit()
    return {"deleted": membership_id}