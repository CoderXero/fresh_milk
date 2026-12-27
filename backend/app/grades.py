"""Bacteria grading — GetGrade + geometric mean (SPEC §5.3, analysis §7).

Legacy `MSMain.GetGrade` Select-Case ordering preserved explicitly:
A wins 0..50001, B covers 50002..200001, C is >200001.
"""
from __future__ import annotations

import math
from typing import Iterable

# Grade percent looked up from settings (defaults per SPEC §2).
GRADE_PERCENT_KEYS = {"A": "grade_a_percent", "B": "grade_b_percent", "C": "grade_c_percent"}


def geometric_mean(readings: Iterable[float]) -> float:
    """Geometric mean of the non-zero bacteria readings (legacy frmBacteria)."""
    vals = [float(r) for r in readings if r and float(r) > 0]
    if not vals:
        return 0.0
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def get_grade(geo_mean: float, settings) -> str:
    """Map a geometric mean to grade A/B/C using the town settings thresholds."""
    if geo_mean <= settings.grade_b_amount:
        return "A"
    if geo_mean <= settings.grade_c_amount:
        return "B"
    return "C"


def grade_percent(grade: str, settings) -> float:
    """Premium/penalty fraction for a grade (A→0.103, B→0.04, C→-0.04)."""
    return float(getattr(settings, GRADE_PERCENT_KEYS[grade]))