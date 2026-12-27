"""Unions CRUD + memberships (SPEC §8: /unions, /memberships)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_worker
from ..db import get_session
from ..models import SupplierUnion
from ..schemas import UnionIn, UnionOut

router = APIRouter(tags=["unions"])


@router.get("/unions", response_model=list[UnionOut])
async def list_unions(session: AsyncSession = Depends(get_session)):
    r = await session.execute(select(SupplierUnion).order_by(SupplierUnion.union_name))
    return r.scalars().all()


@router.post("/unions", response_model=UnionOut, dependencies=[Depends(require_worker())])
async def create_union(body: UnionIn, session: AsyncSession = Depends(get_session)):
    u = SupplierUnion(**body.model_dump())
    session.add(u)
    await session.commit()
    await session.refresh(u)
    return u


@router.put("/unions/{union_id}", response_model=UnionOut, dependencies=[Depends(require_worker())])
async def update_union(union_id: int, body: UnionIn, session: AsyncSession = Depends(get_session)):
    u = (await session.execute(select(SupplierUnion).where(SupplierUnion.id == union_id))).scalar_one_or_none()
    if u is None:
        raise HTTPException(404, "union not found")
    for k, v in body.model_dump().items():
        setattr(u, k, v)
    await session.commit()
    await session.refresh(u)
    return u


@router.delete("/unions/{union_id}", dependencies=[Depends(require_worker())])
async def delete_union(union_id: int, session: AsyncSession = Depends(get_session)):
    u = (await session.execute(select(SupplierUnion).where(SupplierUnion.id == union_id))).scalar_one_or_none()
    if u is None:
        raise HTTPException(404, "union not found")
    await session.delete(u)
    await session.commit()
    return {"deleted": union_id}
