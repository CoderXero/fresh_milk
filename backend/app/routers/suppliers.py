"""Suppliers CRUD (SPEC §8: GET/POST/PUT/DELETE /suppliers?town=, /suppliers/{id}/unions)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_worker
from ..db import get_session
from ..models import Membership, Supplier, SupplierUnion
from ..schemas import SupplierIn, SupplierOut, UnionOut

router = APIRouter(prefix="/suppliers", tags=["suppliers"])


@router.get("", response_model=list[SupplierOut])
async def list_suppliers(town: str | None = Query(None), session: AsyncSession = Depends(get_session)):
    q = select(Supplier)
    if town:
        from ..models import Town
        t = (await session.execute(select(Town).where(Town.name == town))).scalar_one_or_none()
        if t:
            q = q.where(Supplier.town_id == t.id)
    r = await session.execute(q.order_by(Supplier.farm_name))
    return r.scalars().all()


@router.post("", response_model=SupplierOut, dependencies=[Depends(require_worker())])
async def create_supplier(body: SupplierIn, session: AsyncSession = Depends(get_session)):
    s = Supplier(**body.model_dump())
    session.add(s)
    await session.commit()
    await session.refresh(s)
    return s


@router.get("/{supplier_id}", response_model=SupplierOut)
async def get_supplier(supplier_id: int, session: AsyncSession = Depends(get_session)):
    s = (await session.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
    if s is None:
        raise HTTPException(404, "supplier not found")
    return s


@router.put("/{supplier_id}", response_model=SupplierOut, dependencies=[Depends(require_worker())])
async def update_supplier(supplier_id: int, body: SupplierIn, session: AsyncSession = Depends(get_session)):
    s = (await session.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
    if s is None:
        raise HTTPException(404, "supplier not found")
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    await session.commit()
    await session.refresh(s)
    return s


@router.delete("/{supplier_id}", dependencies=[Depends(require_worker())])
async def delete_supplier(supplier_id: int, session: AsyncSession = Depends(get_session)):
    s = (await session.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
    if s is None:
        raise HTTPException(404, "supplier not found")
    await session.delete(s)
    await session.commit()
    return {"deleted": supplier_id}


@router.get("/{supplier_id}/unions", response_model=list[UnionOut])
async def supplier_unions(supplier_id: int, session: AsyncSession = Depends(get_session)):
    r = await session.execute(
        select(SupplierUnion)
        .join(Membership, Membership.union_id == SupplierUnion.id)
        .where(Membership.supplier_id == supplier_id)
    )
    return r.scalars().all()