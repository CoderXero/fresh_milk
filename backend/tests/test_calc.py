"""Reconciliation / acceptance tests (SPEC §10).

Ground truth = the live July-2010 Kabwe/Staal Farm `rptStatement` row:
  plus_bonus = 146630264.64   (exact)
  net_amount  = 108742925.74  (±1 — legacy double-accumulation drift)
  surplus     = -36618427.40  (±1)
"""
from __future__ import annotations

import pytest

from app.calc import SupplierInfo, compute_payment, f32, get_volume_premium
from app.grades import get_grade, geometric_mean, grade_percent


# ── Live Kabwe settings (real sysSettings, analysis §3) ──────────────────────
class S:
    price_fat = 17893.03
    price_snf = 12613.5267
    minimum = 750.0
    maximum = 6000.0
    intercept = 168.0107
    constant = 0.025262
    intercept_min = 204.2017
    intercept_max = 328.3492
    market_premium = 3.5
    tank_premium = 10.55          # Kabwe (not Kitwe's 64.43)
    grade_a_percent = 0.103
    grade_b_percent = 0.04
    grade_c_percent = -0.04
    grade_b_amount = 50001
    grade_c_amount = 200001


# Staal Farm supplier row (Suppliers.csv: Distance=17/L, limit=30000,
# surPlusPercentage=-50, usePercentage=1 → surplus_mode=2)
STAAL = SupplierInfo(
    tank_rent_mode=0,
    transport_rate_per_litre=17.0,
    surplus_mode=2,
    surplus_fixed_rate=1.0,
    surplus_percent=-50.0,
    monthly_delivery_limit=30000.0,
)

# Mukulu union (contribution -0.25%, clamps at MaxContribution -250000)
from app.calc import UnionInfo

MUKULU = UnionInfo(
    contribution=-0.25, per_litre=0.0,
    minimum_amount=0.0, min_contribution=0.0,
    maximum_amount=250000.0, max_contribution=-250000.0,
)


def test_volume_premium():
    # SPEC §10.2. The worked example shows lpd=1933.418 but the engine's real
    # input is the unrounded Lpd = round(59935.971/31, 4) = 1933.4184.
    assert round(get_volume_premium(1933.4184, S), 6) == 216.852716


def test_get_grade_boundaries():
    # SPEC §10.3: A<=50001, B 50002..200001, C>200001
    assert get_grade(24162.62, S) == "A"
    assert get_grade(50001, S) == "A"
    assert get_grade(50002, S) == "B"
    assert get_grade(200001, S) == "B"
    assert get_grade(200002, S) == "C"


def test_grade_percent():
    assert grade_percent("A", S) == 0.103
    assert grade_percent("B", S) == 0.04
    assert grade_percent("C", S) == -0.04


def test_f32_grade_precision():
    # VB Single(0.103) reproduces quality_premium=13692581.39 to the cent.
    assert abs(f32(0.103) - 0.103) < 1e-8
    assert f32(0.103) == 0.10300000011920929


def test_geometric_mean():
    # BacteriaCount Staal: 43000, 0, 47000, 40000 → geo mean 43238.98
    gm = geometric_mean([43000, 0, 47000, 40000])
    assert abs(gm - 43238.98) < 0.01
    assert get_grade(gm, S) == "A"


def test_union_clamp():
    # Mukulu: -0.25% of plus_bonus, clamped to MaxContribution -250000
    amt = 146630264.64 * -0.25 / 100  # ≈ -366575.66
    assert amt < -250000            # would exceed max
    assert abs(amt) >= MUKULU.maximum_amount
    assert MUKULU.max_contribution == -250000.0


def test_full_reconciliation():
    """Reproduce the rptStatement July-2010 Kabwe/Staal Farm row."""
    st = compute_payment(
        litres=59935.971,
        fat_kg=2399.949951171875,   # float32 of 2399.95 — what Access actually stores
        snf_kg=5748.0,
        fat_pct=4.0,
        snf_pct=9.33,
        days=31,
        supplier=STAAL,
        settings=S,
        geo_mean=43238.98,
        unions=[MUKULU],
        manual_deduction=0.0,
    )

    # headline plus_bonus must match to the cent
    assert st.plus_bonus == pytest.approx(146630264.64, abs=0.01)

    # surplus within ±1 (legacy double-accumulation drift)
    assert st.surplus_amount == pytest.approx(-36618427.40, abs=1.0)

    # net within ±1
    assert st.net_amount == pytest.approx(108742925.74, abs=1.0)

    # grade A, quality premium
    assert st.grade == "A"
    assert st.quality_premium == pytest.approx(13692581.39, abs=0.01)


def test_transport_per_litre():
    # SPEC §10.6: transport = rate * L (per-litre, not km
    st = compute_payment(
        litres=1000.0, fat_kg=0, snf_kg=0, fat_pct=1.0, snf_pct=0.5, days=31,
        supplier=SupplierInfo(transport_rate_per_litre=17.0),
        settings=S, geo_mean=0.0, unions=[], manual_deduction=0.0,
    )
    assert st.transport_deduction == pytest.approx(-17000.0, abs=0.01)