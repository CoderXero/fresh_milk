"""Shared helpers: audit logging and full legacy statement computation (SPEC §5)."""
from __future__ import annotations

import calendar
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..calc import SupplierInfo, Statement, UnionInfo, compute_payment
from ..grades import geometric_mean, get_grade, grade_percent
from ..models import (
    Adjustment, AuditLog, Bacteria, Membership, Period, Settings, Supply,
    Supplier, SupplierUnion,
)

# In-memory ring buffer of recent audit entries (also persisted to audit_log).
_AUDIT_RING: list[dict] = []

_DEFAULT_SETTINGS = {
    "price_fat": 17893.03, "price_snf": 12613.5267,
    "minimum": 750.0, "maximum": 6000.0, "intercept": 168.0107,
    "constant": 0.025262, "intercept_min": 204.2017, "intercept_max": 328.3492,
    "market_premium": 3.5, "tank_premium": 10.55,
    "grade_a_percent": 0.103, "grade_b_percent": 0.04, "grade_c_percent": -0.04,
    "grade_b_amount": 50001, "grade_c_amount": 200001,
}


class _SettingsProxy:
    """Expose a settings row (or SPEC §2 defaults) as plain attributes.

    calc.py reads attributes like `settings.price_fat`; the proxy tolerates a
    missing row and lets the engine fall back to the documented live defaults.
    """

    def __init__(self, row: Settings | None):
        self._row = row

    def __getattr__(self, name):
        if name == "_row":
            raise AttributeError(name)
        if self._row is not None:
            v = getattr(self._row, name)
            # coerce Numeric/Decimal → float so calc.py stays pure-float
            if isinstance(v, Decimal):
                return float(v)
            return v
        return _DEFAULT_SETTINGS.get(name, 0)


async def audit(session: AsyncSession, *, actor_sub: str | None, actor_name: str | None,
               event: str, detail: dict | None = None) -> None:
    """Persist an audit entry and mirror it into the in-memory ring buffer."""
    session.add(AuditLog(actor_sub=actor_sub, actor_name=actor_name,
                         event=event, detail=detail or {}))
    await session.flush()
    _AUDIT_RING.append({"event": event, "detail": detail or {}, "actor": actor_name})
    if len(_AUDIT_RING) > 200:
        del _AUDIT_RING[:-200]


def recent_audit(limit: int = 100) -> list[dict]:
    return list(_AUDIT_RING[-limit:])


async def build_statement(session: AsyncSession, *, period_id: int, supplier_id: int) -> Statement:
    """Compute the full legacy payment chain for one supplier/period (SPEC §5).

    Single source of truth behind the Milk Statement report and /payments/run.
    """
    period = (await session.execute(select(Period).where(Period.id == period_id))).scalar_one_or_none()
    supplier = (await session.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
    if period is None or supplier is None:
        return Statement(days=0)

    settings_row = (await session.execute(
        select(Settings).where(Settings.town_id == supplier.town_id)
    )).scalar_one_or_none()
    settings = _SettingsProxy(settings_row)

    supplies = list((await session.execute(
        select(Supply).where(Supply.period_id == period_id, Supply.supplier_id == supplier_id)
        .order_by(Supply.delivered_on)
    )).scalars().all())
    litres = sum(float(s.milk_litres or 0) for s in supplies)
    fat_kg = sum(float(s.butter_fat_kg or 0) for s in supplies)
    snf_kg = sum(float(s.snf_kg or 0) for s in supplies)
    fat_pcts = [float(s.butter_fat_pct) for s in supplies if s.butter_fat_pct is not None]
    snf_pcts = [float(s.snf_pct) for s in supplies if s.snf_pct is not None]
    fat_pct = sum(fat_pcts) / len(fat_pcts) if fat_pcts else 1.0
    snf_pct = sum(snf_pcts) / len(snf_pcts) if snf_pcts else 0.5

    if period.date_from and period.date_to:
        days = (period.date_to - period.date_from).days + 1
    else:
        days = calendar.monthrange(period.year, period.month)[1]

    # Bacteria: geometric mean of non-zero readings; persist derived grade.
    bac = (await session.execute(
        select(Bacteria).where(Bacteria.period_id == period_id, Bacteria.supplier_id == supplier_id)
    )).scalar_one_or_none()
    geo_mean = 0.0
    if bac is not None:
        readings = [bac.reading_1, bac.reading_2, bac.reading_3, bac.reading_4]
        geo_mean = geometric_mean([r for r in readings if r])
        bac.geo_mean = round(geo_mean, 2) if geo_mean else None
        bac.grade = get_grade(geo_mean, settings) if geo_mean else None
        if geo_mean:
            await session.flush()

    unions = list((await session.execute(
        select(SupplierUnion)
        .join(Membership, Membership.union_id == SupplierUnion.id)
        .where(Membership.supplier_id == supplier_id)
    )).scalars().all())
    union_infos = [UnionInfo(
        contribution=float(u.contribution or 0),
        per_litre=float(u.per_litre or 0),
        minimum_amount=float(u.minimum_amount or 0),
        min_contribution=float(u.min_contribution or 0),
        maximum_amount=float(u.maximum_amount or 0),
        max_contribution=float(u.max_contribution or 0),
    ) for u in unions]

    manual = float(sum(
        float(a.amount or 0) for a in (await session.execute(
            select(Adjustment).where(
                Adjustment.period_id == period_id,
                Adjustment.supplier_id == supplier_id,
                Adjustment.kind == "manual",
            )
        )).scalars().all()
    ))

    supplier_info = SupplierInfo(
        tank_rent_mode=int(supplier.tank_rent_mode or 0),
        transport_rate_per_litre=float(supplier.transport_rate_per_litre or 0),
        surplus_mode=int(supplier.surplus_mode or 0),
        surplus_fixed_rate=float(supplier.surplus_fixed_rate or 0),
        surplus_percent=float(supplier.surplus_percent or 0),
        monthly_delivery_limit=float(supplier.monthly_delivery_limit or 0),
    )

    return compute_payment(
        litres=litres, fat_kg=fat_kg, snf_kg=snf_kg,
        fat_pct=fat_pct, snf_pct=snf_pct, days=days,
        supplier=supplier_info, settings=settings,
        geo_mean=geo_mean, unions=union_infos, manual_deduction=manual,
    )