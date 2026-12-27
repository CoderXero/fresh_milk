"""THE calculation engine (SPEC §5) — pure, deterministic functions.

Reproduces the legacy VB6 `TheSupplier.LoadSupplier` chain exactly (analysis §6).
Every rounding point matches the legacy VB `Round` (banker's rounding == Python
`round`). Intermediate products stay at full float precision until the documented
round point.

Faithfulness notes (verified against the live July-2010 Kabwe/Staal Farm
`rptStatement` row — see tests/test_calc.py):

* Grade percent is applied at VB ``Single`` (float32) precision, because the legacy
  read ``GradeAPercent`` from ``sysSettings`` as a Single. ``f32(0.103)`` =
  0.1030000001192… reproduces ``quality_premium`` = 13692581.39 to the cent.
* ``value_of_contents`` is NOT rounded before folding into
  ``sub_total`` (legacy: ``ValueOfContents = PriceFat*Fat + PriceSNF*SNF``, no Round).
* Surplus/net carry a ~±1 unit legacy double-accumulation drift vs the 2010 snapshot
  (the legacy internally used L≈59935.9704 while the statement printed 59935.971);
  the headline ``plus_bonus`` reproduces exactly.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field


def f32(x: float) -> float:
    """VB `Single` precision (float32). Used for grade percent only."""
    return struct.unpack("f", struct.pack("f", x))[0]


@dataclass
class SupplierInfo:
    """The fields of `suppliers` the engine needs (SPEC §2)."""
    tank_rent_mode: int = 0
    transport_rate_per_litre: float = 0.0
    surplus_mode: int = 0            # 0 none, 1 fixed, 2 percentage
    surplus_fixed_rate: float = 0.0
    surplus_percent: float = 0.0
    monthly_delivery_limit: float = 0.0


@dataclass
class UnionInfo:
    contribution: float = 0.0        # percent of plus_bonus (negative = deduction)
    per_litre: float = 0.0
    minimum_amount: float = 0.0
    min_contribution: float = 0.0
    maximum_amount: float = 0.0
    max_contribution: float = 0.0


@dataclass
class Statement:
    """Full payment chain for one supplier over one period (SPEC §5.2–§5.5)."""
    litres: float = 0.0
    fat_kg: float = 0.0
    snf_kg: float = 0.0
    fat_pct: float = 0.0
    snf_pct: float = 0.0
    days: int = 0
    litres_per_day: float = 0.0

    value_of_contents: float = 0.0
    volume_premium_lit: float = 0.0
    sub_total: float = 0.0
    market_premium: float = 0.0
    gross_value: float = 0.0
    tank_premium: float = 0.0

    geo_mean: float = 0.0
    grade: str = "O"
    grade_percent: float = 0.0
    quality_premium: float = 0.0

    plus_bonus: float = 0.0
    premium_price: float = 0.0
    average_price: float = 0.0

    union_deduction: float = 0.0
    manual_deduction: float = 0.0
    transport_deduction: float = 0.0
    surplus_amount: float = 0.0
    surplus_litres: float = 0.0
    surplus_rate: float = 0.0
    surplus_note: str = ""

    total_deductions: float = 0.0
    net_amount: float = 0.0

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


def get_volume_premium(lpd: float, s) -> float:
    """SPEC §5.2 get_volume_premium (legacy MSMain.GetVolumePremiumPerLitre)."""
    if lpd > s.maximum:
        return s.intercept_max
    if lpd < s.minimum:
        return s.intercept_min
    return round(round(lpd, 4) * s.constant + s.intercept, 6)


def clamp_union(amount: float, u: UnionInfo) -> float:
    """Legacy GetUnionContributionAmount (analysis §6.1): clamp to [Min,Max]."""
    if abs(amount) <= u.minimum_amount:
        return u.min_contribution
    if abs(amount) >= u.maximum_amount:
        return u.max_contribution
    return amount


def compute_payment(
    *,
    litres: float,
    fat_kg: float,
    snf_kg: float,
    fat_pct: float,
    snf_pct: float,
    days: int,
    supplier: SupplierInfo,
    settings,
    geo_mean: float = 0.0,
    unions: list[UnionInfo] = field(default_factory=list),
    manual_deduction: float = 0.0,
) -> Statement:
    """Compute the full legacy payment chain for one supplier/period.

    `settings` is the town `settings` row (attributes: price_fat,
    price_snf, minimum, maximum, intercept, constant, intercept_min, intercept_max,
    market_premium, tank_premium, grade_a_percent, grade_b_percent, grade_c_percent,
    grade_b_amount, grade_c_amount).
    """
    st = Statement()
    st.litres = litres
    st.fat_kg = fat_kg
    st.snf_kg = snf_kg
    st.fat_pct = fat_pct
    st.snf_pct = snf_pct
    st.days = days

    # §5.1 aggregates
    st.litres_per_day = round(litres / days, 4) if days else 0.0

    # §5.2 payment chain
    st.value_of_contents = settings.price_fat * fat_kg + settings.price_snf * snf_kg
    st.volume_premium_lit = round(get_volume_premium(st.litres_per_day, settings), 6)
    st.sub_total = round(st.volume_premium_lit * litres + st.value_of_contents, 2)
    st.market_premium = round(settings.market_premium * st.sub_total / 100, 2)
    st.gross_value = round(st.market_premium + st.sub_total, 2)

    # tank premium (legacy TankRent: 0 none, 1 rent deduction, 2 premium addition)
    mode = supplier.tank_rent_mode
    if mode == 1:
        st.tank_premium = round(-litres * settings.tank_premium, 2)
    elif mode == 2:
        st.tank_premium = round(litres * settings.tank_premium, 2)
    else:
        st.tank_premium = 0.0

    # §5.3 grade
    from .grades import get_grade, grade_percent
    st.geo_mean = geo_mean
    st.grade = get_grade(geo_mean, settings) if geo_mean > 0 else "O"
    st.grade_percent = f32(grade_percent(st.grade, settings)) if geo_mean > 0 else 0.0
    st.quality_premium = round(st.gross_value * st.grade_percent, 2) if geo_mean > 0 else 0.0

    st.plus_bonus = round(st.gross_value + st.tank_premium + st.quality_premium, 2)
    st.premium_price = round(st.quality_premium / litres, 2) if litres > 0 else 0.0
    st.average_price = round(st.plus_bonus / litres, 2) if litres > 0 else 0.0

    # §5.4 deductions
    union_ded = 0.0
    for u in unions:
        if u.contribution:
            amt = plus_bonus_pct = st.plus_bonus * u.contribution / 100
        elif u.per_litre:
            amt = litres * u.per_litre
        else:
            amt = 0.0
        union_ded += clamp_union(amt, u)
    st.union_deduction = round(union_ded, 2)
    st.manual_deduction = round(manual_deduction, 2)

    # transport (§6.2): Distance is a per-litre rate, not km
    transport = 0.0
    if supplier.transport_rate_per_litre and supplier.transport_rate_per_litre > 0:
        transport = round(supplier.transport_rate_per_litre * litres * -1, 2)
    st.transport_deduction = transport

    # §5.5 surplus over quota
    st.surplus_litres = 0.0
    st.surplus_rate = 0.0
    st.surplus_amount = 0.0
    if supplier.monthly_delivery_limit and litres > supplier.monthly_delivery_limit:
        rate = supplier.surplus_fixed_rate if supplier.surplus_mode == 1 else (
            supplier.surplus_percent / 100 if supplier.surplus_mode == 2 else 0.0)
        st.surplus_litres = litres - supplier.monthly_delivery_limit
        eff_rate = rate * st.average_price
        st.surplus_rate = eff_rate
        st.surplus_amount = round(st.surplus_litres * eff_rate, 2)
        st.surplus_note = (
            f"Surplus over {supplier.monthly_delivery_limit} "
            f"{'at fixed rate of ' + str(rate) + ' per litre' if supplier.surplus_mode == 1 else str(rate * 100) + '% of full price (' + str(st.average_price) + ')'}"
        )

    st.total_deductions = round(st.union_deduction + st.manual_deduction + st.transport_deduction + st.surplus_amount, 2)
    st.net_amount = round(st.plus_bonus + st.total_deductions, 2)
    return st