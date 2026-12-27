"""Pydantic v2 request/response models (SPEC §4 schemas.py)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class TownIn(BaseModel):
    name: str


class TownOut(TownIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class SupplierIn(BaseModel):
    town_id: int
    legacy_account_number: int | None = None
    supplier_no: int | None = None
    farm_name: str | None = None
    contact: str | None = None
    phone_number: str | None = None
    farm_address: str | None = None
    bank_account: str | None = None
    bank_name: str | None = None
    bank_branch: str | None = None
    date_opened: date | None = None
    transport_rate_per_litre: float | None = None
    distance_km: float | None = None
    tank_rent_mode: int = 0
    transport_charge: int | None = None
    monthly_delivery_limit: float | None = None
    surplus_mode: int = 0
    surplus_fixed_rate: float | None = None
    surplus_percent: float | None = None
    surplus_note: str | None = None


class SupplierOut(SupplierIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class UnionIn(BaseModel):
    union_name: str
    contribution: float = 0
    per_litre: float = 0
    minimum_amount: float | None = None
    min_contribution: float | None = None
    maximum_amount: float | None = None
    max_contribution: float | None = None


class UnionOut(UnionIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class MembershipIn(BaseModel):
    supplier_id: int
    union_id: int


class MembershipOut(MembershipIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class PeriodIn(BaseModel):
    town_id: int
    year: int
    month: int
    label: str | None = None


class PeriodOut(PeriodIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    status: str


class SupplyIn(BaseModel):
    period_id: int
    supplier_id: int
    receipt_number: str | None = None
    delivered_on: date
    milk_kg: float
    butter_fat_pct: float | None = None
    snf_pct: float | None = None


class SupplyOut(SupplyIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    milk_litres: float
    butter_fat_kg: float | None = None
    snf_kg: float | None = None


class BacteriaIn(BaseModel):
    period_id: int
    supplier_id: int
    reading_1: int | None = None
    reading_2: int | None = None
    reading_3: int | None = None
    reading_4: int | None = None
    litres_1: float | None = None
    litres_2: float | None = None
    litres_3: float | None = None
    litres_4: float | None = None
    taken_on: date | None = None


class BacteriaOut(BacteriaIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    geo_mean: float | None = None
    grade: str | None = None


class AdjustmentIn(BaseModel):
    period_id: int
    supplier_id: int
    kind: str = "manual"
    description: str | None = None
    amount: float


class AdjustmentOut(AdjustmentIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class SettingsIn(BaseModel):
    town_id: int
    minimum: float = 750
    maximum: float = 6000
    intercept: float = 168.0107
    constant: float = 0.025262
    intercept_min: float = 204.2017
    intercept_max: float = 328.3492
    price_fat: float = 17893.03
    price_snf: float = 12613.5267
    market_premium: float = 3.5
    tank_premium: float = 10.55
    cost_per_kilometre: float = 1000
    kg_to_litres: float = 0.972762618
    grade_a_amount: int = 0
    grade_a_percent: float = 0.103
    grade_b_amount: int = 50001
    grade_b_percent: float = 0.04
    grade_c_amount: int = 200001
    grade_c_percent: float = -0.04
    company_name: str | None = None


class SettingsOut(SettingsIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class UserOut(BaseModel):
    sub: str
    username: str
    email: str | None = None
    role: str
    is_active: bool