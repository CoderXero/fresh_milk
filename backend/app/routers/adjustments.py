"""Adjustments CRUD (SPEC §8: GET/POST/DELETE /adjustments?period=)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_principal, require_worker
from ..db import get_session
from ..models import Adjustment
from ..schemas import AdjustmentIn, AdjustmentOut
from .helpers import audit

router = APIRouter(prefix="/adjustments", tags=["adjustments"])


@router.get("", response_model=list[AdjustmentOut])
async def list_adjustments(period: int | None = Query(None), session: AsyncSession = Depends(get_session)):
    q = select(Adjustment)
    if period:
        q = q.where(Adjustment.period_id == period)
    r = await session.execute(q.order_by(Adjustment.supplier_id))
    return r.scalars().all()


@router.post("", response_model=AdjustmentOut, dependencies=[Depends(require_worker())])
async def create_adjustment(body: AdjustmentIn, session: AsyncSession = Depends(get_session),
                            principal=Depends(get_principal)):
    row = Adjustment(**body.model_dump())
    session.add(row)
    await session.commit()
    await session.refresh(row)
    await audit(session, actor_sub=principal.sub, actor_name=principal.username,
                event="adjustment.create", detail={"kind": body.kind, "amount": body.amount,
                "supplier_id": body.supplier_id, "period_id": body.period_id})
    return row


@router.delete("/{adjustment_id}", dependencies=[Depends(require_worker())])
async def delete_adjustment(adjustment_id: int, session: AsyncSession = Depends(get_session)):
    row = (await session.execute(select(Adjustment).where(Adjustment.id == adjustment_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "adjustment not found")
    await session.delete(row)
    await session.commit()
    return {"deleted": adjustment_id}