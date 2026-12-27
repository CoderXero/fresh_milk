"""Payments router (SPEC §8: POST /payments/run admin, GET /payments?period=)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_principal, require_admin
from ..db import get_session
from ..models import Adjustment, Supplier
from .helpers import audit, build_statement

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post("/run", dependencies=[Depends(require_admin())])
async def run_payments(period: int = Query(...), session: AsyncSession = Depends(get_session),
                      principal=Depends(get_principal)):
    """Compute net_amount for every supplier in a period; persist as 'payment' adjustments."""
    suppliers = (await session.execute(select(Supplier))).scalars().all()
    results = []
    for sup in suppliers:
        st = await build_statement(session, period_id=period, supplier_id=sup.id)
        if st.net_amount == 0 and st.litres == 0:
            continue
        # persist net_amount as a 'payment' adjustment (idempotent: delete existing first)
        existing = (await session.execute(
            select(Adjustment).where(
                Adjustment.period_id == period,
                Adjustment.supplier_id == sup.id,
                Adjustment.kind == "payment",
            )
        )).scalars().all()
        for e in existing:
            await session.delete(e)
        adj = Adjustment(period_id=period, supplier_id=sup.id, kind="payment",
                            description=f"net_amount for period {period}",
                            amount=st.net_amount)
        session.add(adj)
        results.append({"supplier_id": sup.id, "farm_name": sup.farm_name,
                        "plus_bonus": st.plus_bonus, "net_amount": st.net_amount,
                        "surplus": st.surplus_amount, "total_deductions": st.total_deductions})
    await session.commit()
    await audit(session, actor_sub=principal.sub, actor_name=principal.username,
                event="payments.run", detail={"period_id": period, "count": len(results)})
    return {"period_id": period, "results": results}


@router.get("")
async def list_payments(period: int | None = Query(None), session: AsyncSession = Depends(get_session)):
    q = select(Adjustment).where(Adjustment.kind == "payment")
    if period:
        q = q.where(Adjustment.period_id == period)
    r = await session.execute(q.order_by(Adjustment.supplier_id))
    rows = r.scalars().all()
    return [{"id": a.id, "period_id": a.period_id, "supplier_id": a.supplier_id,
             "description": a.description, "amount": float(a.amount)} for a in rows]