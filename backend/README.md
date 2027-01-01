# Milk Supplier Payment System

Modern FastAPI + PostgreSQL replacement for the legacy VB6/MS Access "Milk Supplier
Payment System". Full spec in [`../SPEC.md`](../SPEC.md); reverse-engineering notes in
[`../analysis.md`](../analysis.md) (under `milk_supplier/`).

## Stack

- **Python 3.12+**, FastAPI + Uvicorn, Pydantic v2
- **PostgreSQL 16** (`asyncpg`, SQLAlchemy 2.0 ORM)
- **OIDC** auth against `https://iam.zambeziblue.com` (client `farm-app`, scopes `farm.admin`/`farm.worker`)
- **Alembic** migrations
- Legacy-exact calculation engine (`app/calc.py`) reproducing `TheSupplier.LoadSupplier`

## Layout

```
backend/
  app/
    main.py      FastAPI app + lifespan
    config.py    pydantic-settings
    db.py        async engine / sessionmaker
    auth.py      OIDC discovery, JWKS, require_scopes, get_principal
    models.py    SQLAlchemy 2.0 models (SPEC §2)
    schemas.py   Pydantic v2 request/response models
    calc.py      THE calculation engine (SPEC §5) — pure functions
    grades.py    GetGrade + geometric mean (SPEC §5.3)
    routers/     auth users towns suppliers unions memberships
                 periods supplies bacteria adjustments settings reports payments audit
                 ui.py (server-rendered HTML pages per SPEC §11)
  templates/     Jinja2 HTML templates (SPEC §11.12)
    base.html        layout, nav, role-gated admin links
    dashboard.html     period summary + quick links
    suppliers/         list, detail, new/edit forms
    supplies/          list, new/edit forms
    bacteria/          list
  alembic/      migrations
  tests/         reconciliation + unit tests
  etl/migrate.py one-time Access(.mdb) → PostgreSQL ETL (SPEC §9)
```

## Run locally

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -e .
cp .env.example .env          # adjust DATABASE_URL
createdb farm             # or: docker run postgres:16
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --port 8095
```

## Reconciliation tests

```bash
.venv/bin/pytest tests/ -q
```

`tests/test_calc.py` reproduces the live July-2010 Kabwe/Staal Farm `rptStatement` row
(`plus_bonus=146630264.64` exact, `net_amount`/`surplus` within ±1) plus volume-premium,
GetGrade boundary, union-clamp, and transport checks (SPEC §10).

## ETL (Access → PostgreSQL)

```bash
MDB_PATH=/path/to/MilkSuppliers.mdb \
DATABASE_URL=postgresql://farm:farm@localhost/farm \
.venv/bin/python etl/migrate.py
```

Idempotent and re-runnable. Exports each table via `mdbtools`, loads towns, suppliers,
unions, memberships, settings (real Kitwe/Kabwe values), supplies (with derived
`milk_litres`/`butter_fat_kg`/`snf_kg`), bacteria (geo-mean + grade), and manual adjustments.

## API

See [`../SPEC.md`](../SPEC.md) §7 (reports) and §8 (REST surface).

## Deploy (OpenPAAS)

Deployed as a single service on the `llama` node at port 8095, published at
`farm-milk.default.abafishi.com`. See `/home/zero/apps/open_paas/README.md`.