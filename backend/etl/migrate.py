"""One-time ETL: Access (.mdb) → PostgreSQL (SPEC §9).

Idempotent and re-runnable: truncates each table then reloads from the MDB.
Uses mdbtools (mdb-export) to dump each table to CSV, then loads via psycopg2.

Usage:
    MDB_PATH=/path/to/MilkSuppliers.mdb DATABASE_URL=postgresql://farm:farm@localhost/farm \
        python etl/migrate.py

Env:
    MDB_PATH      path to the legacy .mdb (default: known location)
    DATABASE_URL  sync psycopg2 URL (default postgresql+psycopg2://farm:farm@localhost/farm
                  — the +psycopg2 driver suffix is stripped for psycopg2.connect)
    MDBTOOLS    path to mdb-export (default: mdb-export on PATH)
"""
from __future__ import annotations

import csv
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import psycopg2

MDB_PATH = os.environ.get("MDB_PATH", "/home/zero/apps/milk_supplier/MilkSupplier/db/MilkSuppliers.mdb")
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg2://farm:farm@localhost/farm"
).replace("postgresql+psycopg2://", "postgresql://")
MDBTOOLS = os.environ.get("MDBTOOLS", "mdb-export")

KG_TO_LITRES = 0.972762618

# Real live sysSettings values (analysis §3); per-town overrides below.
SETTINGS_DEFAULTS = {
    "minimum": 750, "maximum": 6000, "intercept": 168.0107, "constant": 0.025262,
    "intercept_min": 204.2017, "intercept_max": 328.3492,
    "price_fat": 17893.03, "price_snf": 12613.5267, "market_premium": 3.5,
    "tank_premium": 10.55, "cost_per_kilometre": 1000, "kg_to_litres": KG_TO_LITRES,
    "grade_a_amount": 0, "grade_a_percent": 0.103,
    "grade_b_amount": 50001, "grade_b_percent": 0.04,
    "grade_c_amount": 200001, "grade_c_percent": -0.04,
}
TOWN_TANK_PREMIUM = {"Kitwe": 64.43}  # outlier per analysis §3

TOWNS = ["Kitwe", "Lusaka", "Mazabuka", "Kabwe"]


def _export(table: str, outdir: Path) -> Path:
    """Dump one MDB table to CSV via mdb-export. Returns the CSV path.
    Returns an empty CSV (headerless) if the table is missing.
    """
    out = outdir / f"{table}.csv"
    env = dict(os.environ)
    # mdbtools lib path if extracted to /tmp/mdbtools
    libdir = "/tmp/mdbtools/usr/lib/x86_64-linux-gnu"
    if os.path.isdir(libdir):
        env["LD_LIBRARY_PATH"] = libdir
    try:
        with open(out, "w") as fh:
            subprocess.run([MDBTOOLS, MDB_PATH, table], stdout=fh, check=True, env=env)
    except (subprocess.CalledProcessError, FileNotFoundError):
        out.write_text("")
    return out


def _rows(csv_path: Path) -> list[dict]:
    if not csv_path.exists() or csv_path.stat().st_size == 0:
        return []
    with open(csv_path, newline="", encoding="utf-8", errors="replace") as fh:
        return list(csv.DictReader(fh))


def _num(s, default=0.0):
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def _int(s, default=0):
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return default


def _date(s):
    """Parse legacy 'MM/DD/YY HH:MM:SS' or 'MM/DD/YYYY' → date."""
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%m/%d/%y %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%m/%d/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _geometric_mean(readings: list[float]) -> float:
    import math
    vals = [r for r in readings if r and r > 0]
    if not vals:
        return 0.0
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def _grade(gm: float) -> str:
    if gm <= 50001:
        return "A"
    if gm <= 200001:
        return "B"
    return "C"


def main() -> None:
    conn = psycopg2.connect(DATABASE_URL)
    conn.autocommit = False
    cur = conn.cursor()
    cur.execute("CREATE SCHEMA IF NOT EXISTS farm")
    conn.commit()

    with tempfile.TemporaryDirectory() as tmpdir:
        outdir = Path(tmpdir)
        tables = ["Towns", "Suppliers", "SupplierUnions", "Membership", "sysSettings",
                  "sysOtherSettings", "Supplies", "BacteriaCount", "AddOrLess", "sysLogFile"]
        data = {t: _rows(_export(t, outdir)) for t in tables}

        # 1. Towns
        cur.execute("TRUNCATE farm.towns CASCADE")
        for name in TOWNS:
            cur.execute("INSERT INTO farm.towns (name) VALUES (%s) ON CONFLICT (name) DO NOTHING", (name,))
        conn.commit()
        print(f"[1] towns: {len(TOWNS)}")

        cur.execute("SELECT id, name FROM farm.towns")
        town_id = {name: tid for tid, name in cur.fetchall()}

        # 2. Suppliers
        cur.execute("TRUNCATE farm.suppliers CASCADE")
        sup_by_acct = {}  # (town, account) -> supplier_id
        for r in data["Suppliers"]:
            town = r.get("Town", "").strip()
            acct = _int(r.get("AccountNumber"))
            tank_rent = _int(r.get("TankRent"))
            use_fixed = _int(r.get("useFixed"))
            use_pct = _int(r.get("usePercentage"))
            surplus_mode = 1 if use_fixed == 1 else (2 if use_pct == 1 else 0)
            cur.execute("""
                INSERT INTO farm.suppliers
                  (legacy_account_number, supplier_no, town_id, farm_name, contact,
                   phone_number, farm_address, bank_account, bank_name, bank_branch,
                   date_opened, transport_rate_per_litre, tank_rent_mode, transport_charge,
                   monthly_delivery_limit, surplus_mode, surplus_fixed_rate, surplus_percent, surplus_note)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (town_id, legacy_account_number) DO NOTHING
                RETURNING id
            """, (
                acct, _int(r.get("Supplier")), town_id.get(town), r.get("FarmName"),
                r.get("Contact"), r.get("PhoneNumber"), r.get("FarmAddress"),
                r.get("BankAccount"), r.get("BankName"), r.get("BankBranch"),
                _date(r.get("DateOpened")), _num(r.get("Distance")), tank_rent,
                _int(r.get("TransportCharge")), _num(r.get("monthlyDeliveryLimit")),
                surplus_mode, _num(r.get("surplusFixedRate")), _num(r.get("surPlusPercentage")),
                r.get("surplusCalcUsed"),
            ))
            row = cur.fetchone()
            if row:
                sup_by_acct[(town, acct)] = row[0]
        conn.commit()
        print(f"[2] suppliers: {len(data['Suppliers'])} (resolved {len(sup_by_acct)})")

        # 3. SupplierUnions
        cur.execute("TRUNCATE farm.supplier_unions CASCADE")
        union_by_name = {}
        for r in data["SupplierUnions"]:
            name = r.get("UnionName", "").strip()
            cur.execute("""
                INSERT INTO farm.supplier_unions
                  (union_name, contribution, per_litre, minimum_amount, min_contribution,
                   maximum_amount, max_contribution)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (union_name) DO NOTHING RETURNING id
            """, (name, _num(r.get("Contribution")), _num(r.get("PerLitre")),
                  _num(r.get("MinimumAmount")), _num(r.get("MinContribution")),
                  _num(r.get("MaximumAmount")), _num(r.get("MaxContribution"))))
            row = cur.fetchone()
            if row:
                union_by_name[name] = row[0]
        conn.commit()
        print(f"[3] supplier_unions: {len(data['SupplierUnions'])}")

        # 4. Memberships
        cur.execute("TRUNCATE farm.memberships CASCADE")
        for r in data["Membership"]:
            town = r.get("Town", "").strip()
            acct = _int(r.get("AccountNumber"))
            union_name = r.get("SupplierUnion", "").strip()
            sid = sup_by_acct.get((town, acct))
            uid = union_by_name.get(union_name)
            if sid and uid:
                cur.execute("""
                    INSERT INTO farm.memberships (supplier_id, union_id)
                    VALUES (%s,%s) ON CONFLICT (supplier_id, union_id) DO NOTHING
                """, (sid, uid))
        conn.commit()
        print(f"[4] memberships: {len(data['Membership'])}")

        # 5. settings (one row per town)
        cur.execute("TRUNCATE farm.settings CASCADE")
        for r in data["sysSettings"]:
            town = r.get("Town", "").strip()
            tid = town_id.get(town)
            if not tid:
                continue
            tp = TOWN_TANK_PREMIUM.get(town, 10.55)
            cur.execute("""
                INSERT INTO farm.settings
                  (town_id, minimum, maximum, intercept, constant, intercept_min, intercept_max,
                   price_fat, price_snf, market_premium, tank_premium, cost_per_kilometre,
                   kg_to_litres, grade_a_amount, grade_a_percent, grade_b_amount, grade_b_percent,
                   grade_c_amount, grade_c_percent, grade_d_amount, grade_e_amount, grade_f_amount)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (town_id) DO NOTHING
            """, (tid, _num(r.get("Minimum"), 750), _num(r.get("Maximum"), 6000),
                  _num(r.get("Intercept"), 168.0107), _num(r.get("Constant"), 0.025262),
                  _num(r.get("InterceptMin"), 204.2017), _num(r.get("InterceptMax"), 328.3492),
                  _num(r.get("PriceFat"), 17893.03), _num(r.get("PriceSNF"), 12613.5267),
                  _num(r.get("MarketPremium"), 3.5), tp, _num(r.get("CostPerKilometer"), 1000),
                  _num(r.get("KgToLitres"), KG_TO_LITRES), _int(r.get("GradeAAmount")),
                  _num(r.get("GradeAPercent"), 0.103), _int(r.get("GradeBAmount"), 50001),
                  _num(r.get("GradeBPercent"), 0.04), _int(r.get("GradeCAmount"), 200001),
                  _num(r.get("GradeCPercent"), -0.04), 0, 0, 0))
        conn.commit()
        print(f"[5] settings: {len(data['sysSettings'])}")

        # 5b. sysOtherSettings → company_* on each town's settings row
        other = data["sysOtherSettings"]
        if other:
            o = other[0]
            for town, tid in town_id.items():
                cur.execute("""
                    UPDATE farm.settings SET
                      company_name=%s, company_contacts=%s, po_box=%s, physical_address=%s,
                      phone_numbers=%s, fax_numbers=%s, email=%s, www=%s
                    WHERE town_id=%s
                """, (o.get("CompanyName"), o.get("Contacts"), o.get("POBox"),
                      o.get("PhysicalAddress"), o.get("PhoneNumbers"), o.get("FaxNumbers"),
                      o.get("EmailAddress"), o.get("WWW"), tid))
            conn.commit()
            print(f"[5b] company settings merged into {len(town_id)} towns")

        # 6. Periods (from distinct month/year in Supplies)
        import calendar
        cur.execute("TRUNCATE farm.periods CASCADE")
        periods = {}  # (year, month) -> period_id
        for r in data["Supplies"]:
            d = _date(r.get("TheDate"))
            if not d:
                continue
            key = (d.year, d.month)
            if key not in periods:
                last_day = calendar.monthrange(d.year, d.month)[1]
                cur.execute("""
                    INSERT INTO farm.periods (town_id, year, month, label, date_from, date_to, status)
                    VALUES (%s,%s,%s,%s,%s,%s,'open')
                    ON CONFLICT (town_id, year, month) DO NOTHING RETURNING id
                """, (None, d.year, d.month, f"{d.year}-{d.month:02d}",
                      d.replace(day=1), d.replace(day=last_day)))
                row = cur.fetchone()
                if row:
                    periods[key] = row[0]
                else:
                    cur.execute("SELECT id FROM farm.periods WHERE year=%s AND month=%s LIMIT 1", key)
                    p = cur.fetchone()
                    if p:
                        periods[key] = p[0]
        conn.commit()
        print(f"[6] periods: {len(periods)}")

        # 7. Supplies
        cur.execute("TRUNCATE farm.supplies CASCADE")
        n = 0
        for r in data["Supplies"]:
            town = r.get("Town", "").strip()
            acct = _int(r.get("AccountNumber"))
            sid = sup_by_acct.get((town, acct))
            if not sid:
                continue
            d = _date(r.get("TheDate"))
            pid = periods.get((d.year, d.month)) if d else None
            if not pid:
                continue
            kg = _num(r.get("Quantity"))
            bf_pct = _num(r.get("ButterFat"))
            snf_pct = _num(r.get("SNF"))
            litres = round(kg * KG_TO_LITRES, 3)
            bf_kg = round(bf_pct / 100 * kg, 3)
            snf_kg = round(snf_pct / 100 * kg, 3)
            cur.execute("""
                INSERT INTO farm.supplies
                  (period_id, supplier_id, receipt_number, delivered_on, milk_kg,
                   milk_litres, butter_fat_pct, butter_fat_kg, snf_pct, snf_kg)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (pid, sid, r.get("ReceiptNumber"), d, kg, litres,
                  bf_pct, bf_kg, snf_pct, snf_kg))
            n += 1
        conn.commit()
        print(f"[7] supplies: {n}")

        # 8. BacteriaCount
        cur.execute("TRUNCATE farm.bacteria CASCADE")
        n = 0
        for r in data["BacteriaCount"]:
            town = r.get("Town", "").strip()
            acct = _int(r.get("AccountNumber"))
            sid = sup_by_acct.get((town, acct))
            if not sid:
                continue
            d = _date(r.get("TheDate1"))
            pid = periods.get((d.year, d.month)) if d else None
            if not pid:
                continue
            r1 = _int(r.get("Bacteria1"))
            r2 = _int(r.get("Bacteria2"))
            r3 = _int(r.get("Bacteria3"))
            r4 = _int(r.get("Bacteria4"))
            geo = _geometric_mean([r1, r2, r3, r4])
            cur.execute("""
                INSERT INTO farm.bacteria
                  (period_id, supplier_id, reading_1, reading_2, reading_3, reading_4,
                   litres_1, litres_2, litres_3, litres_4, geo_mean, grade, taken_on)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (period_id, supplier_id) DO NOTHING
            """, (pid, sid, r1 or None, r2 or None, r3 or None, r4 or None,
                  _num(r.get("Litres1")) or None, _num(r.get("Litres2")) or None,
                  _num(r.get("Litres3")) or None, _num(r.get("Litres4")) or None,
                  round(geo, 2) if geo else None, _grade(geo) if geo else None, d))
            n += 1
        conn.commit()
        print(f"[8] bacteria: {n}")

        # 9. AddOrLess → adjustments(kind='manual')
        cur.execute("TRUNCATE farm.adjustments CASCADE")
        n = 0
        for r in data["AddOrLess"]:
            town = r.get("Town", "").strip()
            acct = _int(r.get("AccountNumber"))
            sid = sup_by_acct.get((town, acct))
            if not sid:
                continue
            d = _date(r.get("TheDate"))
            pid = periods.get((d.year, d.month)) if d else None
            if not pid:
                continue
            cur.execute("""
                INSERT INTO farm.adjustments (period_id, supplier_id, kind, description, amount)
                VALUES (%s,%s,'manual',%s,%s)
            """, (pid, sid, r.get("Desc"), _num(r.get("Amount"))))
            n += 1
        conn.commit()
        print(f"[9] adjustments: {n}")

    cur.execute("SELECT count(*) FROM farm.suppliers")
    print(f"[done] suppliers in DB: {cur.fetchone()[0]}")
    conn.close()


if __name__ == "__main__":
    main()