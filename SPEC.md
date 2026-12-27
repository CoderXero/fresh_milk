# SPEC — Milk Supplier Payment System (modern)

Full system specification for the modernized application described in `analysis.md`.
Following this document end-to-end yields a working, legacy-faithful replacement for the VB6
desktop app. Every business rule, constant, and field name is grounded in the reverse-engineering
in `analysis.md` (§ references point there).

## 0. Stack & top-level decisions

| Concern | Decision |
|---|---|
| Language | Python 3.12+ |
| Framework | FastAPI + Uvicorn, Pydantic v2 |
| Persistence | PostgreSQL 16 (`asyncpg` driver, SQLAlchemy 2.0 ORM) |
| Auth | OAuth 2.0 / OpenID Connect against `https://iam.zambeziblue.com` — client_id `farm-app`, scopes `farm.admin`, `farm.worker` |
| Migrations | Alembic |
| Reporting | On-demand JSON endpoints (API §7) + optional PDF via a server-side renderer (e.g. WeasyPrint over HTML templates that mirror the Crystal layouts) |
| Deployment | Single container; stateless; DB only |
| Legacy compat | Calculation engine reproduces `TheSupplier.LoadSupplier` exactly (§5) |
| Existing code | `MilkSupplier/fresh_milk/backend` is the starting skeleton — swap MySQL→Postgres, scopes→`farm.*`, and complete the gaps listed in §9 |

## 1. Authentication (OAuth / OIDC)

### 1.1 IdP configuration

```
issuer:       https://iam.zambeziblue.com
discovery:         https://iam.zambeziblue.com/.well-known/openid-configuration
client_id:         farm-app
scopes:            farm.admin   (administrators)
                   farm.worker    (everyday users)
grant:             authorization_code + PKCE (S256)
                   device_code (optional, for CLI/batch clients)
algorithms:        RS256 (JWKS from the issuer's jwks_uri)
claims observed:   sub, username, email, groups, roles
```

The discovery document is live-fetched and cached at startup (60 s TTL);
JWKS keys cached and rotated on `kid` miss.

### 1.2 Flow

- **Browser clients**: `/auth/login` → redirect to issuer `authorize` (PKCE S256, scope
  `openid profile email farm.worker`, plus `farm.admin` if the caller's local role is admin);
  callback `/auth/callback` → exchange code → validate JWT against JWKS (RS256, `iss`, `aud`,
  `exp` enforced) → issue a session cookie (`HttpOnly`, `SameSite=Lax`, 8 h) or return a bearer
  JWT.
- **API clients**: bearer JWT from any grant; the API never holds a client secret except at the
  token exchange.
- **Logout**: `/auth/logout` clears cookie; no local revocation list needed for short-lived JWTs.

### 1.3 Scope → role mapping

| Scope held | Role | Capabilities |
|---|---|---|
| `farm.admin` | admin | everything (settings, users, suppliers, period close, archive, payments, reports) |
| `farm.worker` | worker | delivery entry, bacteria entry, supplier view, report read |

Rules:
- If the token contains neither scope → `403` at login.
- If it contains both → admin.
- Roles are **not** stored locally beyond an optional local allow-list for bootstrapping;
  authorization is scope-based on every request (`require_scopes("farm.worker")`
  or `("farm.admin")` decorators on routers.
- Local user row (`users`) is keyed on the IdP `sub`, carries `username`, `email`, `role`,
  `is_active`, and an optional `town` default. Created lazily on first login (JIT provisioning).

### 1.4 Endpoints

```
GET  /auth/login        → redirect to issuer (state=CSRF cookie)
GET  /auth/callback        → code exchange, JWKS validate, set session, JIT user
POST /auth/logout
GET  /auth/me             → {sub, username, email, role, scopes}
```

Legacy note: `sysUserList` (plaintext) is **not migrated**. The `admin` account maps to
the IdP user with `farm.admin`; everyone else gets `farm.worker`.

## 2. Data model (PostgreSQL)

Schema name `farm`. Alembic migration creates all of it. Legacy column names are kept where the
legacy name is still meaningful (marked *legacy*), because migration and report parity depend on
them; renames are noted.

```sql
-- towns (legacy: Towns)
towns(id serial PK, name text UNIQUE NOT NULL)          -- Kitwe, Lusaka, Mazabuka, Kabwe

-- users (new; replaces sysUserList)
users(id serial PK, sub text UNIQUE NOT NULL, username text NOT NULL,
      email text, role text NOT NULL CHECK (role IN ('admin','worker')),
      is_active bool NOT NULL DEFAULT true, created_at timestamptz)

-- suppliers (legacy: Suppliers)
suppliers(id serial PK,
       legacy_account_number integer,          -- *legacy* AccountNumber (town-scoped)
       supplier_no integer,                    -- *legacy* Supplier (Pastel no)
       town_id int FK towns,
       farm_name text, contact text, phone_number text,
       farm_address text,
       bank_account text, bank_name text, bank_branch text,
       date_opened date,
       transport_rate_per_litre numeric(12,4), -- *legacy* Distance (per-litre rate, not km)
       distance_km numeric(10,2),             -- optional future km-based model
       tank_rent_mode smallint CHECK (tank_rent_mode IN (0,1,2)),  -- *legacy* TankRent
       transport_charge smallint,
       monthly_delivery_limit numeric(12,3),
       surplus_mode smallint CHECK (surplus_mode IN (0,1,2)), -- *legacy* useFixed/usePercentage
       surplus_fixed_rate numeric(12,4),
       surplus_percent numeric(6,2),          -- *legacy* surPlusPercentage (e.g. 50.0 = -0.5 factor)
       surplus_note text,                     -- *legacy* surplusCalcUsed
       created_at timestamptz)
UNIQUE (town_id, legacy_account_number)

-- supplier_unions (legacy: SupplierUnions)
supplier_unions(id serial PK, union_name text UNIQUE NOT NULL,
       contribution numeric(6,3),      -- percent of PlusBonus; negative = deduction
       per_litre numeric(12,4),
       minimum_amount numeric(12,2), min_contribution numeric(12,2),
       maximum_amount numeric(12,2), max_contribution numeric(12,2))

-- memberships (legacy: Membership)
memberships(id serial PK, supplier_id int FK suppliers,
       union_id int FK supplier_unions, UNIQUE(supplier_id, union_id))

-- periods (new; replaces the destructive month-end archive)
periods(id serial PK, town_id int FK towns,
       year int, month int,                    -- unique month for a town
       label text,                            -- e.g. "2010-07"
       date_from date, date_to date,
       status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
       created_at timestamptz)
UNIQUE (town_id, year, month)

-- supplies (legacy: Supplies) — one row per delivery
supplies(id serial PK, period_id int FK periods,
       supplier_id int FK suppliers,
       receipt_number text,
       delivered_on date NOT NULL,
       milk_kg numeric(12,3),                  -- *legacy* Quantity
       milk_litres numeric(12,3),             -- derived kg*KgToLitres
       butter_fat_pct numeric(5,2),           -- *legacy* ButterFat %
       butter_fat_kg numeric(12,3),           -- derived
       snf_pct numeric(5,2),
       snf_kg numeric(12,3),                  -- derived
       created_at timestamptz)
UNIQUE (period_id, supplier_id, receipt_number)

-- bacteria (legacy: BacteriaCount)
bacteria(id serial PK, period_id int FK periods, supplier_id int FK suppliers,
       reading_1 int, reading_2 int, reading_3 int, reading_4 int,
       litres_1 numeric(10,3), litres_2 numeric(10,3),
       litres_3 numeric(10,3), litres_4 numeric(10,3),
       geo_mean numeric(12,2), grade char(1),  -- A/B/C via GetGrade
       taken_on date)

-- adjustments (legacy: AddOrLess / tempAddOrLess / Payments / Bonuses / CashAdvance merged)
adjustments(id serial PK, period_id int FK periods, supplier_id int FK suppliers,
       kind text CHECK (kind IN ('union','manual','transport','surplus',
                                'payment','bonus','cash_advance')),
       description text, amount numeric(14,2),  -- negative = deduction
       created_at timestamptz)

-- settings (legacy: sysSettings) — one row per town
settings(id serial PK, town_id int FK towns,
       minimum numeric(10,2) DEFAULT 750, maximum numeric(10,2) DEFAULT 6000,
       intercept numeric(12,6) DEFAULT 168.0107, constant numeric(12,6) DEFAULT 0.025262,
       intercept_min numeric(12,6) DEFAULT 204.2017, intercept_max numeric(12,6) DEFAULT 328.3492,
       price_fat numeric(14,4) DEFAULT 17893.03, price_snf numeric(14,4) DEFAULT 12613.5267,
       market_premium numeric(6,3) DEFAULT 3.5,
       tank_premium numeric(12,4) DEFAULT 10.55,
       cost_per_kilometre numeric(12,4) DEFAULT 1000,
       kg_to_litres numeric(12,9) DEFAULT 0.972762618,
       grade_a_amount int DEFAULT 0, grade_a_percent numeric(6,3) DEFAULT 0.103,
       grade_b_amount int DEFAULT 50001, grade_b_percent numeric(6,3) DEFAULT 0.04,
       grade_c_amount int DEFAULT 200001, grade_c_percent numeric(6,3) DEFAULT -0.04,
       grade_d_amount int DEFAULT 0, grade_e_amount int DEFAULT 0, grade_f_amount int DEFAULT 0,
       company_name text, company_contacts text, po_box text, physical_address text,
       phone_numbers text, fax_numbers text, email text, www text,
       signature text,
       UNIQUE (town_id))
-- Defaults above are the REAL live sysSettings values (Kitwe), captured in analysis §3.
-- tank_premium is per-town: Kitwe 64.43, others ~10.5.

-- audit_log (legacy: sysLogFile)
audit_log(id bigserial PK, actor_sub text, actor_name text, event text,
       detail jsonb, at timestamptz DEFAULT now())
```

### 2.1 Derived vs stored

- `supplies.milk_litres`, `butter_fat_kg`, `snf_kg` are **derived** on insert
  (`kg*KgToLitres`, `(pct/100)*kg`) and stored for report parity (legacy stored them too).
- `bacteria.geo_mean` and `grade` are derived on save (geometric mean of non-zero readings;
  `GetGrade` per §5.3).
- Payment/bonus/cash-advance rows live in `adjustments` with a `kind`, preserving the three
  legacy archive tables (`Payments`, `Bonuses`, `CashAdvance`) as kinds rather than tables.

### 2.2 Legacy → Postgres mapping summary

| Legacy (Access) | Postgres | Note |
|---|---|---|
| `Suppliers` | `suppliers` | `Distance` → `transport_rate_per_litre` |
| `Supplies` | `supplies` | `Quantity` → `milk_kg`; `Supplier` text → `supplier_id` FK |
| `BacteriaCount` | `bacteria` | 4 slots preserved |
| `SupplierUnions`, `Membership` | `supplier_unions`, `memberships` | |
| `AddOrLess`, `tempAddOrLess` | `adjustments(kind=manual/union/transport/surplus)` | |
| `Payments`,`Bonuses`,`CashAdvance` | `adjustments(kind=payment/bonus/cash_advance)` | was archive-only |
| `sysSettings` | `settings` | per town |
| `sysOtherSettings` | `settings` (company_* columns) | merged |
| `sysUserList` | **dropped** → `users` (JIT from OIDC) | |
| `sysLogFile` | `audit_log` | |
| `sysTables` | **dropped** → `periods.status` | archive becomes non-destructive |
| `rpt*` staging tables | **dropped** → computed on demand | §7 |
| views `viewSupplies` etc. | SQL queries / `supplies` columns | |

## 3. Configuration

Environment (`.env`):

```
DATABASE_URL=postgresql+asyncpg://farm:farm@db:5432/farm
OIDC_ISSUER=https://iam.zambeziblue.com
OIDC_DISCOVERY_URL=https://iam.zambeziblue.com/.well-known/openid-configuration
OIDC_CLIENT_ID=farm-app
OIDC_CLIENT_SECRET=<secret if confidential>
OIDC_REDIRECT_URI=https://<host>/auth/callback
OIDC_SCOPES=openid profile email farm.worker
SESSION_COOKIE_SECURE=true
```

## 4. Project layout

```
backend/
  app/
    main.py            # FastAPI app, lifespan (DB engine, settings cache)
    config.py          # pydantic-settings
    db.py              # async engine, sessionmaker, get_session
    auth.py            # OIDC discovery, JWKS, require_scopes, get_principal
    models.py          # SQLAlchemy 2.0 models for §2
    schemas.py         # Pydantic v2 request/response models
    calc.py            # THE calculation engine (§5) — pure functions
    grades.py          # GetGrade + geometric mean (§5.3)
    routers/
      auth.py users.py towns.py suppliers.py unions.py memberships.py
      periods.py supplies.py bacteria.py adjustments.py settings.py
      reports.py payments.py audit.py
  alembic/            # migrations
  tests/
```

## 5. Calculation engine (must be legacy-exact)

Pure, deterministic functions in `calc.py`. Reproduce `TheSupplier.LoadSupplier` exactly
(analysis §6). Inputs: a period's supplies for a supplier, the town `settings`, the supplier row,
and the membership list.

### 5.1 Aggregates (per period, per supplier)

```
L   = sum(supplies.milk_litres)
Fat = sum(supplies.butter_fat_kg)
SNF = sum(supplies.snf_kg)
fat_pct = avg(supplies.butter_fat_pct)     # default 1.0 if no supplies
snf_pct = avg(supplies.snf_pct)           # default 0.5 if no supplies
D   = days in the period (legacy DaysInThisMonth)
Lpd = round(L / D, 4)
```

### 5.2 Payment chain

```
value_of_contents   = round(price_fat*Fat + price_snf*SNF, 2)
volume_premium_lit  = round(get_volume_premium(Lpd, settings), 6)
    get_volume_premium(lpd, s):
        if lpd > s.maximum: return s.intercept_max
        if lpd < s.minimum: return s.intercept_min
        return round(round(lpd,4)*s.constant + s.intercept, 6)
sub_total = round(volume_premium_lit*L + value_of_contents, 2)
market_premium = round(s.market_premium * sub_total / 100, 2)
gross_value = round(market_premium + sub_total, 2)
tank_premium = {0: 0, 1: round(-L*s.tank_premium,2), 2: round(L*s.tank_premium,2)}[supplier.tank_rent_mode]
grade = get_grade(geo_mean, settings)   # §5.3
quality_premium = round(gross_value * grade_percent, 2)
plus_bonus = round(gross_value + tank_premium + quality_premium, 2)
premium_price = round(quality_premium / L, 2) if L>0 else 0
average_price = round(plus_bonus / L, 2) if L>0 else 0
```

### 5.3 Grades (GetGrade)

```
get_grade(gm, s): "A" if gm <= s.grade_b_amount else
                  "B" if gm <= s.grade_c_amount else "C"
grade_percent: A→s.grade_a_percent (0.103), B→s.grade_b_percent (0.04), C→s.grade_c_percent (-0.04)
geo_mean = geometric mean of bacteria readings (non-zero slots)
```

> Legacy `Select Case` ordering preserved: A wins `0..50001`, B covers `50002..200001`,
> C is `>200001`.

### 5.4 Deductions (DoAddOrLess)

```
add_or_less = 0
for m in memberships(supplier):
    u = m.union
    amt = (plus_bonus * u.contribution/100) if u.contribution else
          (L * u.per_litre) if u.per_litre else 0
    add_or_less += clamp_union(amt, u)      # min/max clamps per analysis §6.1

add_or_less += sum(adjustments(kind in manual))
add_or_less += transport                   # round(supplier.transport_rate_per_litre * L, 2) * -1
add_or_less += surplus                    # §6.3 below

total_deductions = add_or_less
net_amount = round(plus_bonus + total_deductions, 2)
```

### 5.5 Surplus over quota

```
rate = supplier.surplus_fixed_rate if mode==fixed
     else supplier.surplus_percent/100 if mode==percentage
if L > supplier.monthly_delivery_limit:
    surplus = L - supplier.monthly_delivery_limit
    effective_rate = rate * average_price
    add_or_less += round(surplus * effective_rate, 2)
```

**Verified against live data** (rptStatement July 2010 Kabwe/Staal Farm): L=59935.971,
limit=30000 → surplus=29935.971, rate=−1223.225 → contribution=−36,618,427.40. ✓

### 5.6 Rounding rules (preserve legacy exactly)

- `Lpd`: round 4; `volume_premium_lit`: round 6; money: round 2.
- Legacy used VB `Round` (banker's rounding). Use Python `round` (also banker's) — match.
- All intermediate products kept at full float precision until the documented round points.

## 6. Period lifecycle (replaces month-end archive)

1. Admin creates a `period` (town, year, month). `status='open'`.
2. Supplies/bacteria/adjustments are entered against `period_id`.
3. At close: `status='closed'`. Closing **does not delete** anything; it freezes.
   - Legacy destructive copy→clear is now a no-op state transition (non-destructive,
   reversible, auditable). `periods.status` + `audit_log` replace `sysTables`/`SaveArchive`.
4. Reports and payment runs operate on a closed period's snapshot.

## 7. Reports (API catalog)

Each legacy Crystal report → an on-demand JSON endpoint (and an optional HTML
template that mirrors the Crystal layout). The legacy `rpt*` staging tables are gone; the
computation happens at request time from `supplies`/`bacteria`/`adjustments`.

| Legacy report | Endpoint | Source |
|---|---|---|
| Milk Statement | `GET /reports/statement?period=&town=` | full calc per supplier + `plus_bonus`, `net_amount` |
| Farmer's listing | `GET /reports/farmers?town=` | `suppliers` + town |
| Milk Delivery | `GET /reports/deliveries?period=&town=` | `supplies` |
| Bacteria Count / GeoMean | `GET /reports/bacteria?period=&town=` | `bacteria` |
| Average Prices | `GET /reports/average-prices?period=&town=` | calc `average_price` |
| Management Summary | `GET /reports/management-summary?period=&town=` | aggregate |
| Bank Account Details | `GET /reports/bank-details?town=` | `suppliers` |
| Union Deductions | `GET /reports/union-deductions?period=&town=` | `memberships`+`adjustments` |
| Daily Intake | `GET /reports/daily-intake?period=&town=` | `supplies` |
| Premier Accounting | `GET /reports/premier?period=&town=` | `suppliers` (TotalLitres>1) |
| Additions/Deductions | `GET /reports/adjustments?period=&town=` | `adjustments` |
| Daily Deliveries | `GET /reports/daily-deliveries?town=&date=` | `supplies` |
| Deductions Description | `GET /reports/deductions?period=&town=` | `adjustments` |
| Transport Levy | `GET /reports/transport?period=&town=` | `suppliers.transport_rate_per_litre` |

All report endpoints require `farm.worker` (read) — no admin-only reports.

## 8. REST API surface

```
# auth
GET  /auth/login  GET /auth/callback  POST /auth/logout  GET /auth/me

# towns / users
GET/POST/PUT/DELETE /towns
GET  /users            (admin)   GET /users/{sub}

# suppliers
GET/POST/PUT/DELETE /suppliers?town=
GET/PUT /suppliers/{id}/unions

# unions & membership
GET/POST/PUT/DELETE /unions
GET/POST/DELETE /memberships

# periods
GET/POST/PUT /periods   POST /periods/{id}/close  POST /periods/{id}/reopen  (admin)

# transactions
GET/POST/PUT/DELETE /supplies?period=
GET/POST/PUT/DELETE /bacteria?period=
GET/POST/DELETE /adjustments?period=

# settings (admin)
GET/PUT /settings?town=

# reports (farm.worker)
GET /reports/*  (catalog §7)

# payments
POST /payments/run        (admin) — compute net_amount for a period
GET  /payments?period=

# audit
GET /audit-log  (admin)
```

Conventions: JSON bodies, `snake_case`; town-scoped queries take `?town=`; `period` is
`period_id`. All writes are audited to `audit_log`.

## 9. Migration plan (Access → Postgres)

A one-time ETL script (`etl/migrate.py`) using `mdbtools` (already extracted to
`/tmp/milkschema.sql`; run via `mdb-json`/`mdb-export`):

1. **Towns** → `towns` (Kitwe, Lusaka, Mazabuka, Kabwe).
2. **Suppliers** → `suppliers`: `AccountNumber`→`legacy_account_number`,
   `Supplier`→`supplier_no`, `Distance`→`transport_rate_per_litre`,
   `TankRent`→`tank_rent_mode`, `monthlyDeliveryLimit`→`monthly_delivery_limit`,
   `useFixed`→`surplus_mode=1`, `usePercentage`→`surplus_mode=2`,
   `surPlusPercentage`→`surplus_percent`, `surplusFixedRate`→`surplus_fixed_rate`.
3. **SupplierUnions** → `supplier_unions`; **Membership** → `memberships`.
4. **sysSettings** → `settings` (one row per town, real values from analysis §3).
5. **sysOtherSettings** → company_* columns on the Kitwe settings row (or a shared row).
6. **Supplies** → `supplies`: `Supplier` text → resolve `supplier_id` by
   `(town, legacy_account_number)`; derive `milk_litres`, `butter_fat_kg`, `snf_kg`;
   assign `period_id` from `TheDate` (year, month).
7. **BacteriaCount** → `bacteria`; compute `geo_mean` + `grade`.
8. **AddOrLess** → `adjustments(kind='manual')`.
9. **Archive DB** `Payments/Bonuses/CashAdvance` → `adjustments(kind=payment/bonus/cash_advance)`.
10. **sysUserList** → **not migrated** (OIDC JIT). Optionally seed `users` for `admin`.
11. **sysLogFile** → `audit_log` (optional).

Idempotent, re-runnable; every step logs row counts. Post-migration, run the **reconciliation**
in §10.

## 10. Reconciliation / acceptance tests

Acceptance criteria (must all pass):

1. **Statement parity** — recompute the July 2010 Kabwe/Staal Farm `rptStatement` row:
   `plus_bonus=146630264.64`, `net_amount=108742925.74`, `surplus=−36618427.40`. The engine
   must reproduce these to the cent. (Verified in analysis §6.3.)
2. **Volume premium** — `get_volume_premium(1933.418)` with the live constants
   = `1933.418*0.025262 + 168.0107 = 216.852716`. ✓
3. **GetGrade** — `24162.62` → Grade A (`≤50001`); boundary tests at 50001/50002 and
   200001/200002.
4. **Union clamps** — Mukulu −0.25% of PlusBonus; Tank Rent −10.55/L; clamps at
   `MinContribution/MaxContribution`.
5. **Grade percent** — A=0.103, B=0.04, C=−0.04 applied to `gross_value`.
6. **Transport** — `transport_rate_per_litre * L` (per-litre, not km).
7. **Report parity** — each §7 endpoint returns figures matching the legacy Crystal output for
   a chosen month.

## 11. UI design (admin & user interfaces)

The legacy VB6 desktop app had separate forms for data entry and reporting.
The modern replacement is a **server-rendered HTML UI** (no SPA, no build step) served alongside
the REST API, using Jinja2 templates and minimal vanilla JS for interactivity.

### 11.1 Layout & navigation

```
┌─────────────────────────────────────────────────────────────┐
│  Farm Milk · [Town ▼] · [Period ▼]     [username] [logout]  │
├─────────────────────────────────────────────────────────────┤
│  [Dashboard] [Suppliers] [Deliveries] [Bacteria]          │
│  [Adjustments] [Reports] [Settings] [Audit]  (admin only)   │
└─────────────────────────────────────────────────────────────┘
```

- **Top bar**: global town selector + period selector (persisted in session/localStorage).
  Admin sees "Settings" and "Audit"; worker sees only the first five.
- **No build tools**: single `static/` dir with one CSS file (`app.css`), zero JS frameworks.
- **Server-rendered pages** (Jinja2), not a React/Vue SPA. Forms POST to the API,
  responses redirect or re-render with flash messages.

### 11.2 Dashboard (`/`)

| Section | Worker | Admin | Notes |
|---|---|---|---|
| Current period summary | ✓ | ✓ | total litres, total suppliers, open/closed status |
| Quick links | ✓ | ✓ | "New delivery", "New bacteria reading" |
| Recent audit entries | — | last 10 | `GET /audit-log?limit=10` |
| Supplier count | ✓ | ✓ | `GET /suppliers?town=` count |
| Period status | ✓ | ✓ | open → "entry open", closed → "locked" |

**Data source**: aggregate queries on `supplies`, `periods`, `audit_log`.

### 11.3 Suppliers list (`/suppliers`)

| Column | Worker | Admin | Notes |
|---|---|---|---|
| Town | ✓ | ✓ | from `towns.name` |
| Farm name | ✓ | ✓ | |
| Contact / phone | ✓ | ✓ | |
| Monthly limit | — | ✓ | `monthly_delivery_limit` |
| Surplus mode | — | ✓ | `surplus_mode` (fixed/percentage) |
| Actions | view | view / edit / delete | edit/delete admin-only | `GET /suppliers/{id}`, `PUT`, `DELETE` |

**Filters**: town dropdown (from top bar), search by farm name.

**Create/edit form** (admin): all `suppliers` columns from §2, including
`transport_rate_per_litre`, `tank_rent_mode`, `surplus_*`, `monthly_delivery_limit`.
Validation: `legacy_account_number` unique per town; `transport_rate_per_litre` ≥ 0.

**Unions tab** (on supplier detail): list `memberships` for the supplier; add/remove union
membership (admin).

### 11.4 Deliveries / supplies (`/supplies`)

| Column | Worker | Admin | Notes |
|---|---|---|---|
| Date | ✓ | ✓ | `delivered_on` |
| Supplier | ✓ | ✓ | |
| Receipt # | ✓ | ✓ | `receipt_number` |
| Milk (kg) | ✓ | ✓ | `milk_kg` |
| Butter fat % | ✓ | ✓ | `butter_fat_pct` |
| SNF % | ✓ | ✓ | `snf_pct` |
| Actions | view | view / edit / delete | edit/delete admin-only |

**Filters**: period (from top bar), supplier dropdown, date range.

**Create/edit form** (admin or worker depending on role): date, supplier, receipt_number,
milk_kg, butter_fat_pct, snf_pct. Derived fields (`milk_litres`, `butter_fat_kg`, `snf_kg`)
computed server-side on insert (§2.1) and displayed read-only.

**Bulk entry**: not in v1; single-row forms only.

### 11.5 Bacteria readings (`/bacteria`)

| Column | Worker | Admin | Notes |
|---|---|---|---|
| Date | ✓ | ✓ | `taken_on` |
| Supplier | ✓ | ✓ | |
| Reading 1–4 | ✓ | ✓ | `reading_1..4` |
| Litres 1–4 | ✓ | ✓ | `litres_1..4` |
| Geo mean | ✓ | ✓ | computed, read-only |
| Grade | ✓ | ✓ | computed, read-only (A/B/C) |
| Actions | view | view / edit / delete | |

**Filters**: period, supplier, date range.

**Create/edit form**: date, supplier, four reading slots (integers), four litres slots.
`geo_mean` and `grade` computed on save (§5.3); displayed read-only after save.

### 11.6 Adjustments (`/adjustments`)

| Column | Worker | Admin | Notes |
|---|---|---|---|
| Date | ✓ | ✓ | `created_at` |
| Supplier | ✓ | ✓ | |
| Kind | ✓ | ✓ | `union`, `manual`, `transport`, `surplus`, `payment`, `bonus`, `cash_advance` |
| Description | ✓ | ✓ | |
| Amount | ✓ | ✓ | negative = deduction |
| Actions | view | view / edit / delete | |

**Filters**: period, supplier, kind.

**Create/edit form** (admin): period, supplier, kind dropdown, description, amount.
Negative amounts allowed (deductions).

**Worker view**: read-only list, no edit form.

### 11.7 Reports (`/reports`)

A directory page listing all 14 reports from §7. Each report link
opens a **server-rendered HTML table** (not JSON) that mirrors the legacy Crystal layout:

- **Milk Statement** (`/reports/statement`): full §5 calc per supplier; columns: farm, L, Fat, SNF,
  plus_bonus, deductions, net_amount.
- **Farmer's listing** (`/reports/farmers`): farm name, town, contact, phone.
- **Milk Delivery** (`/reports/deliveries`): date, supplier, receipt, kg.
- **Bacteria Count** (`/reports/bacteria`): supplier, readings 1–4, geo_mean, grade.
- **Average Prices** (`/reports/average-prices`): supplier, average_price per litre.
- **Management Summary** (`/reports/management-summary`): totals across suppliers.
- **Bank Account Details** (`/reports/bank-details`): farm, bank_account, bank_name.
- **Union Deductions** (`/reports/union-deductions`): supplier, union, contribution.
- **Daily Intake** (`/reports/daily-intake`): date, total litres.
- **Premier Accounting** (`/reports/premier`): suppliers with TotalLitres > 1.
- **Additions/Deductions** (`/reports/adjustments`): supplier, kind, amount.
- **Daily Deliveries** (`/reports/daily-deliveries`): date, supplier, kg (filtered by `?date=`).
- **Deductions Description** (`/reports/deductions`): supplier, description, amount.
- **Transport Levy** (`/reports/transport`): supplier, transport_rate_per_litre.

**Period/town selectors** at the top of each report page (from global state).

**Export**: each report page has a "Download CSV" link (server-side CSV generation, not JS).

### 11.8 Settings (`/settings`) — admin only

**Per-town settings form** (one row per town, §2 schema):

- Minimum/maximum delivery limits, intercept/constant for volume premium,
  grade thresholds (`grade_a/b/c_amount`, `grade_a/b/c_percent`), pricing (`price_fat`, `price_snf`),
  `market_premium`, `tank_premium`, `kg_to_litres`.
- Company info: `company_name`, `company_contacts`, `po_box`, `physical_address`,
  `phone_numbers`, `fax_numbers`, `email`, `www`, `signature` (image upload → stored as base64
  in `settings.signature` (or file path; see §11.9).
- **Validation**: numeric fields validated client-side (HTML5 `type="number"` + `step`),
  server-side (Pydantic).
- **Town selector**: dropdown; settings saved per town.
- **Save**: `PUT /settings?town=` with JSON body.

### 11.9 Audit log (`/audit-log`) — admin only

| Column | Notes |
|---|---|
| Timestamp | `at` |
| Actor | `actor_name` (from `users`) |
| Event | `event` (e.g. `supply_created`, `period_closed`) |
| Detail | `detail` (JSON, rendered as key-value table) |

**Filters**: date range, actor, event.

**Pagination**: 50 rows per page; prev/next links.

### 11.10 Period management (`/periods`) — admin only

| Column | Notes |
|---|---|
| Label | e.g. "2010-07" |
| Status | open / closed |
| Actions | close / reopen (admin), view supplies |

**Close period**: `POST /periods/{id}/close` → `status='closed'`, audit entry.
**Reopen period**: `POST /periods/{id}/reopen` → `status='open'`, audit entry.

### 11.11 Role-based visibility

| Page | Worker | Admin | Notes |
|---|---|---|---|
| Dashboard | ✓ | ✓ | |
| Suppliers | view | full CRUD | |
| Deliveries | view + create | full CRUD | |
| Bacteria | view + create | full CRUD | |
| Adjustments | view | full CRUD | |
| Reports | ✓ | ✓ | all 14 reports |
| Settings | — | ✓ | |
| Audit | — | ✓ | |
| Periods | — | ✓ | |

**Implementation**: Jinja2 template conditional (`{% if role == "admin" %}...{% endif %}`);
API routes enforce `require_scopes("farm.admin")` or `require_scopes("farm.worker")`.

### 11.12 Static assets & styling

```
backend/
  app/
    templates/
      base.html       # top bar, nav, flash messages
      dashboard.html
      suppliers/
        list.html
        detail.html
        form.html
      supplies/
        list.html
        form.html
      bacteria/
        list.html
        form.html
      adjustments/
        list.html
        form.html
      reports/
        statement.html
        farmers.html
        ... (one per report)
      settings.html
      audit.html
      periods.html
    static/
      app.css         # single stylesheet, no frameworks
```

**CSS design**: minimal, legible, mobile-friendly. System font stack (`system-ui, sans-serif`),
muted colors (grays, one accent for primary actions), generous padding (1rem), readable font sizes
(16px base, 1.2rem for headers). No dark mode in v1.

**Flash messages**: server sets `?flash=success` or `?flash=error` in redirect URL;
`base.html` renders a colored banner.

**Forms**: standard HTML forms (no AJAX in v1); POST to API endpoints; redirect on success.

### 11.13 CSV export

Each report page includes a "Download CSV" link → `GET /reports/{name}/csv` →
server-side CSV generation (Python `csv.DictWriter`), `Content-Disposition: attachment`.

**Implementation**: new route per report (`/reports/statement/csv`, `/reports/farmers/csv`, etc.),
or a single `/reports/{name}/csv` dispatcher that calls the same query as the HTML version
and formats as CSV.

### 11.14 Out of scope for v1

- **Bulk data entry** (CSV import for supplies/bacteria): future.
- **PDF export** (Crystal-parity PDFs): future, using WeasyPrint.
- **Real-time collaboration** (two users editing same period): not needed; optimistic locking via
  `updated_at` timestamp on `supplies`/`bacteria`/`adjustments` (optional v1.1).
- **Mobile app**: web UI is responsive; native app out of scope.
- **Email notifications** (period close, supplier alerts): future.

## 12. Open questions (for customer sign-off)

Carried from `analysis.md` §10; these are the only genuinely ambiguous items:

1. **`PriceFat`=17893 / `PriceSNF`=12613** produce per-litre value-of-contents ≈ 1900 — far above
   plausible 2010 Zambian milk prices. Likely a calibrated convention. Preserve the coded
   formula; confirm the constants are intended.
2. **Surplus label vs math** (−0.5% printed, −50 factor used) — keep math, fix label. Confirm.
3. **`TankRent` enum** (1=rent, 2=premium) duplicated as a `Tank Rent` union (−10.55/L) — pick
   one source of truth. Recommend `tank_rent_mode` on supplier.
4. **Grade range overlap** — make thresholds explicit (A≤50001<B≤200001<C). Confirm A/B boundaries.
5. **Scopes**: `farm.admin` = admins, `farm.worker` = everyday users (per task.md). Confirm any
   town-scoped restriction is desired (single-tenant assumed).
