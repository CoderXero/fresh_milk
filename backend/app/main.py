"""FastAPI app entrypoint (SPEC §4 main.py)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import settings
from .db import engine
from .models import Base
from .routers import (
    adjustments, audit, auth, bacteria, memberships, payments, periods,
    reports, settings as settings_router, suppliers, supplies, towns, unions, ui, users,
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

# Static files and templates (SPEC §11.12)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

# UI router FIRST so / dashboard takes precedence over /static
from .routers import ui
app.include_router(ui.router)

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
app.include_router(ui.router)  # ui.router defines @router.get("/") which takes precedence

# Legacy root route moved to ui.router; this is a fallback for health checks only
# (removed the JSON root that was shadowing ui.router.dashboard)


@app.get("/health")
async def health():
    return {"status": "ok"}