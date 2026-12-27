"""SQLAlchemy 2.0 models for the `farm` schema (SPEC §2).

Legacy column names are kept where the legacy name is still meaningful (marked
*legacy*); renames are noted in comments.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    JSON, BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    Numeric, String, UniqueConstraint, func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

SCHEMA = "farm"


class Base(DeclarativeBase):
    metadata_schema = SCHEMA


class Town(Base):
    __tablename__ = "towns"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sub: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    username: Mapped[str] = mapped_column(String(80), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="worker")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("town_id", "legacy_account_number", name="uq_supplier_town_account"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    legacy_account_number: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # *legacy* AccountNumber
    supplier_no: Mapped[int | None] = mapped_column(BigInteger, nullable=True)            # *legacy* Supplier (Pastel no)
    town_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.towns.id"), nullable=False)
    farm_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    contact: Mapped[str | None] = mapped_column(String(200), nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    farm_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bank_account: Mapped[str | None] = mapped_column(String(80), nullable=True)
    bank_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    bank_branch: Mapped[str | None] = mapped_column(String(120), nullable=True)
    date_opened: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    transport_rate_per_litre: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)  # *legacy* Distance
    distance_km: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    tank_rent_mode: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)  # *legacy* TankRent 0/1/2
    transport_charge: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    monthly_delivery_limit: Mapped[float | None] = mapped_column(Numeric(12, 3), nullable=True)
    surplus_mode: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)  # 0 none,1 fixed,2 percentage
    surplus_fixed_rate: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    surplus_percent: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)  # *legacy* surPlusPercentage
    surplus_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    town = relationship("Town", lazy="selectin")


class SupplierUnion(Base):
    __tablename__ = "supplier_unions"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    union_name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    contribution: Mapped[float] = mapped_column(Numeric(6, 3), nullable=False, default=0)
    per_litre: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    minimum_amount: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    min_contribution: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    maximum_amount: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    max_contribution: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("supplier_id", "union_id", name="uq_membership_supplier_union"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    supplier_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.suppliers.id"), nullable=False)
    union_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.supplier_unions.id"), nullable=False)

    union = relationship("SupplierUnion", lazy="selectin")


class Period(Base):
    __tablename__ = "periods"
    __table_args__ = (
        UniqueConstraint("town_id", "year", "month", name="uq_period_town_year_month"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    town_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.towns.id"), nullable=True)
    year: Mapped[int] = mapped_column(BigInteger, nullable=False)
    month: Mapped[int] = mapped_column(BigInteger, nullable=False)
    label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    date_from: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    date_to: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    town = relationship("Town", lazy="selectin")


class Supply(Base):
    __tablename__ = "supplies"
    __table_args__ = (
        UniqueConstraint("period_id", "supplier_id", "receipt_number", name="uq_supply_period_supplier_receipt"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    period_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.periods.id"), nullable=False)
    supplier_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.suppliers.id"), nullable=False)
    receipt_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    delivered_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    milk_kg: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)        # *legacy* Quantity
    milk_litres: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)    # derived kg*KgToLitres
    butter_fat_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)                # *legacy* ButterFat %
    butter_fat_kg: Mapped[float | None] = mapped_column(Numeric(12, 3), nullable=True)                # derived
    snf_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    snf_kg: Mapped[float | None] = mapped_column(Numeric(12, 3), nullable=True)                      # derived
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    supplier = relationship("Supplier", lazy="selectin")


class Bacteria(Base):
    __tablename__ = "bacteria"
    __table_args__ = (
        UniqueConstraint("period_id", "supplier_id", name="uq_bacteria_period_supplier"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    period_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.periods.id"), nullable=False)
    supplier_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.suppliers.id"), nullable=False)
    reading_1: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reading_2: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reading_3: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reading_4: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    litres_1: Mapped[float | None] = mapped_column(Numeric(10, 3), nullable=True)
    litres_2: Mapped[float | None] = mapped_column(Numeric(10, 3), nullable=True)
    litres_3: Mapped[float | None] = mapped_column(Numeric(10, 3), nullable=True)
    litres_4: Mapped[float | None] = mapped_column(Numeric(10, 3), nullable=True)
    geo_mean: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    grade: Mapped[str | None] = mapped_column(String(1), nullable=True)
    taken_on: Mapped[dt.date | None] = mapped_column(Date, nullable=True)


class Adjustment(Base):
    __tablename__ = "adjustments"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('union','manual','transport','surplus','payment','bonus','cash_advance')",
            name="ck_adjustment_kind",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    period_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.periods.id"), nullable=False)
    supplier_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.suppliers.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)  # negative = deduction
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Settings(Base):
    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("town_id", name="uq_settings_town"), {"schema": SCHEMA})

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    town_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.towns.id"), nullable=False)
    minimum: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False, default=750)
    maximum: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False, default=6000)
    intercept: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False, default=168.0107)
    constant: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False, default=0.025262)
    intercept_min: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False, default=204.2017)
    intercept_max: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False, default=328.3492)
    price_fat: Mapped[float] = mapped_column(Numeric(14, 4), nullable=False, default=17893.03)
    price_snf: Mapped[float] = mapped_column(Numeric(14, 4), nullable=False, default=12613.5267)
    market_premium: Mapped[float] = mapped_column(Numeric(6, 3), nullable=False, default=3.5)
    tank_premium: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=10.55)
    cost_per_kilometre: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=1000)
    kg_to_litres: Mapped[float] = mapped_column(Numeric(12, 9), nullable=False, default=0.972762618)
    grade_a_amount: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    grade_a_percent: Mapped[float] = mapped_column(Numeric(6, 3), nullable=False, default=0.103)
    grade_b_amount: Mapped[int] = mapped_column(BigInteger, nullable=False, default=50001)
    grade_b_percent: Mapped[float] = mapped_column(Numeric(6, 3), nullable=False, default=0.04)
    grade_c_amount: Mapped[int] = mapped_column(BigInteger, nullable=False, default=200001)
    grade_c_percent: Mapped[float] = mapped_column(Numeric(6, 3), nullable=False, default=-0.04)
    grade_d_amount: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    grade_e_amount: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    grade_f_amount: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    company_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    company_contacts: Mapped[str | None] = mapped_column(String(255), nullable=True)
    po_box: Mapped[str | None] = mapped_column(String(120), nullable=True)
    physical_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone_numbers: Mapped[str | None] = mapped_column(String(120), nullable=True)
    fax_numbers: Mapped[str | None] = mapped_column(String(120), nullable=True)
    email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    www: Mapped[str | None] = mapped_column(String(120), nullable=True)
    signature: Mapped[str | None] = mapped_column(String(255), nullable=True)

    town = relationship("Town", lazy="selectin")


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor_sub: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    event: Mapped[str] = mapped_column(String(80), nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())