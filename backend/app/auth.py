"""OAuth2 / OIDC authentication (SPEC §1).

* Discovery document fetched + cached at startup (60 s TTL).
* JWKS keys cached, rotated on `kid` miss.
* `require_scopes("farm.worker")` / `("farm.admin")` router guards.
* JIT user provisioning keyed on the IdP `sub`.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import jwt

from .config import settings
from .db import SessionLocal
from .models import User

bearer = HTTPBearer(auto_error=False)

_discovery_cache: dict[str, Any] = {}
_discovery_ts: float = 0.0
_jwks_cache: dict[str, Any] = {}
_jwks_ts: float = 0.0
_DISCOVERY_TTL = 60
_JWKS_TTL = 300


@dataclass
class Principal:
    sub: str
    username: str
    email: str | None
    role: str
    scopes: set[str] = field(default_factory=set)
    claims: dict[str, Any] = field(default_factory=dict)


async def _get_discovery() -> dict[str, Any]:
    global _discovery_cache, _discovery_ts
    now = time.time()
    if _discovery_cache and now - _discovery_ts < _DISCOVERY_TTL:
        return _discovery_cache
    url = settings.oidc_discovery_url
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(url)
        r.raise_for_status()
        _discovery_cache = r.json()
        _discovery_ts = now
    return _discovery_cache


async def _get_jwks(kid: str | None = None) -> dict[str, Any]:
    global _jwks_cache, _jwks_ts
    now = time.time()
    if _jwks_cache and now - _jwks_ts < _JWKS_TTL:
        keys = _jwks_cache.get("keys", [])
        if kid is None or any(k.get("kid") == kid for k in keys):
            return _jwks_cache
    disc = await _get_discovery()
    jwks_uri = disc["jwks_uri"]
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(jwks_uri)
        r.raise_for_status()
        _jwks_cache = r.json()
        _jwks_ts = now
    return _jwks_cache


def _decode_token(token: str) -> dict[str, Any]:
    """Decode + validate a JWT against the issuer's JWKS (RS256).
    Enforces iss, aud, exp.
    """
    disc = _discovery_cache  # may be empty; refreshed lazily by caller
    unverified_header = jwt.get_unverified_header(token)
    kid = unverified_header.get("kid")
    jwks = _jwks_cache
    keys = jwks.get("keys", [])
    key = next((k for k in keys if k.get("kid") == kid), None)
    if key is None:
        raise HTTPException(status_code=401, detail="unknown kid")
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256"],
        audience=settings.oidc_client_id,
        issuer=settings.oidc_issuer,
    )
    return claims


async def _decode_token_async(token: str) -> dict[str, Any]:
    await _get_discovery()  # ensure cache warm
    await _get_jwks()
    return _decode_token(token)


async def get_principal(request: Request) -> Principal | None:
    """Resolve the caller from a bearer JWT or session cookie. None if anonymous."""
    # Dev bypass: synthesize a principal with configured scopes (no IdP needed).
    if settings.dev_auth:
        scopes = set(settings.dev_auth_scopes.split())
        role = "admin" if "farm.admin" in scopes else "worker"
        return Principal(sub="dev", username="dev", email=None, role=role, scopes=scopes)

    # 1. Bearer header
    creds: HTTPAuthorizationCredentials | None = None
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    # 2. Session cookie
    if creds is None:
        token = request.cookies.get("farm_session")
        if token:
            creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    if creds is None:
        return None

    try:
        claims = await _decode_token_async(creds.credentials)
    except HTTPException:
        return None
    except Exception:
        return None

    scopes_raw = claims.get("scope", "")
    if isinstance(scopes_raw, list):
        scopes = set(scopes_raw)
    else:
        scopes = set(str(scopes_raw).split())

    role = "admin" if "farm.admin" in scopes else "worker"
    sub = claims.get("sub", "")
    username = claims.get("username") or claims.get("name") or sub
    email = claims.get("email")

    # JIT provisioning
    async with SessionLocal() as session:
        from sqlalchemy import select
        result = await session.execute(select(User).where(User.sub == sub))
        user = result.scalar_one_or_none()
        if user is None:
            user = User(sub=sub, username=username, email=email, role=role)
            session.add(user)
            await session.commit()
        elif user.role != role:
            user.role = role
            await session.commit()

    return Principal(sub=sub, username=username, email=email, role=role, scopes=scopes, claims=claims)


def require_scopes(*required: str):
    """Router dependency factory: require the caller to hold all `required` scopes."""
    async def _dep(request: Request) -> Principal:
        principal = await get_principal(request)
        if principal is None:
            raise HTTPException(status_code=401, detail="not authenticated")
        if settings.dev_auth:
            return principal
        missing = [s for s in required if s not in principal.scopes]
        if missing:
            raise HTTPException(status_code=403, detail=f"missing scopes: {missing}")
        return principal
    return _dep


def require_worker():
    return require_scopes("farm.worker")


def require_admin():
    return require_scopes("farm.admin")