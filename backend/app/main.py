"""FastAPI app entrypoint (SPEC §4 main.py)."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .db import engine
from .models import Base
from .routers import (
    adjustments, audit, auth, bacteria, memberships, payments, periods,
    reports, settings as settings_router, suppliers, supplies, towns, unions, users,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Warm the OIDC discovery cache at startup (SPEC §1.1).
    try:
        from .auth import _get_discovery
        await _get_discovery()
    except Exception:
        pass  # IdP may be unreachable at boot; refreshed lazily
    yield
    await engine.dispose()


app = FastAPI(title="Milk Supplier Payment System", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(towns.router)
app.include_router(suppliers.router)
app.include_router(unions.router)
app.include_router(memberships.router)
app.include_router(periods.router)
app.include_router(supplies.router)
app.include_router(bacteria.router)
app.include_router(adjustments.router)
app.include_router(settings_router.router)
app.include_router(reports.router)
app.include_router(payments.router)
app.include_router(audit.router)


@app.get("/")
async def root():
    from fastapi.responses import RedirectResponse, JSONResponse
    # If a session cookie survived the OIDC round-trip, show a tiny
    # dashboard; otherwise kick to login.
    return JSONResponse({"status": "ok", "hint": "GET /auth/me to confirm identity; reports under /reports/"})


@app.get("/health")
async def health():
    return {"status": "ok"}