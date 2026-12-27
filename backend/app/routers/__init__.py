"""Router registry (SPEC §4 routers/)."""
from . import (
    adjustments, audit, auth, bacteria, memberships, payments,
    periods, reports, settings, supplies, towns, unions, users,
)

__all__ = [
    "adjustments", "audit", "auth", "bacteria", "memberships", "payments",
    "periods", "reports", "settings", "supplies", "towns", "unions", "users",
]