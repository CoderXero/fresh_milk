"""Auth router (SPEC §1.4): /auth/login, /auth/callback, /auth/logout, /auth/me.

Browser flow: authorization_code + PKCE (S255→S256), session cookie.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from ..auth import Principal, get_principal, require_worker
from ..config import settings

router = APIRouter(prefix="/auth", tags=["auth"])


def _pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


@router.get("/login")
async def login(request: Request):
    state = secrets.token_urlsafe(16)
    verifier, challenge = _pkce_pair()
    # stash for the callback (signed lightly; fine for this deployment
    request.state.oauth_state = state
    request.state.oauth_verifier = verifier
    disc = await _discovery()
    authorize_url = disc["authorization_endpoint"]
    params = {
        "response_type": "code",
        "client_id": settings.oidc_client_id,
        "redirect_uri": settings.oidc_redirect_uri,
        "scope": settings.oidc_scopes,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    resp = RedirectResponse(f"{authorize_url}?{urlencode(params)}", status_code=302)
    # store verifier/state in a short-lived cookie for the callback
    resp.set_cookie("oauth_state", state, httponly=True, samesite="lax", max_age=600)
    resp.set_cookie("oauth_verifier", verifier, httponly=True, samesite="lax", max_age=600)
    return resp


async def _discovery():
    from ..auth import _get_discovery
    return await _get_discovery()


@router.get("/callback")
async def callback(request: Request, code: str | None = None, state: str | None = None):
    # After RP-initiated logout the IdP lands here with no code; send the
    # user back to the sign-in flow instead of erroring.
    if code is None:
        return RedirectResponse("/auth/login", status_code=303)
    cookie_state = request.cookies.get("oauth_state")
    verifier = request.cookies.get("oauth_verifier")
    if cookie_state and state and cookie_state != state:
        raise HTTPException(400, "state mismatch")
    if not verifier:
        verifier = getattr(request.state, "oauth_verifier", None)

    disc = await _discovery()
    token_url = disc["token_endpoint"]
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(token_url, data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.oidc_redirect_uri,
            "client_id": settings.oidc_client_id,
            "code_verifier": verifier or "",
        })
        if r.status_code != 200:
            raise HTTPException(401, f"token exchange failed: {r.text[:200]}")
        tok = r.json()

    access_token = tok.get("access_token")
    if not access_token:
        raise HTTPException(401, "no access_token in response")

    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(
        "farm_session", access_token,
        httponly=True, samesite="lax", secure=settings.session_cookie_secure,
        max_age=settings.session_ttl_hours * 3600,
    )
    resp.delete_cookie("oauth_state")
    resp.delete_cookie("oauth_verifier")
    return resp


@router.post("/logout")
async def logout(request: Request):
    """RP-initiated logout: end the IdP session, then land back on sign-in."""
    resp = RedirectResponse("/auth/login", status_code=303)
    try:
        disc = await _discovery()
        end_session = disc.get("end_session_endpoint")
        if end_session:
            resp = RedirectResponse(
                f"{end_session}?{urlencode({'post_logout_redirect_uri': settings.oidc_redirect_uri})}",
                status_code=303,
            )
    except Exception:
        pass  # IdP unreachable → fall back to /auth/login
    resp.delete_cookie("farm_session")
    resp.delete_cookie("oauth_state")
    resp.delete_cookie("oauth_verifier")
    return resp


@router.get("/me")
async def me(request: Request, principal: Principal | None = Depends(get_principal)):
    if principal is None:
        return {"authenticated": False}
    return {
        "authenticated": True,
        "sub": principal.sub,
        "username": principal.username,
        "email": principal.email,
        "role": principal.role,
        "scopes": sorted(principal.scopes),
    }