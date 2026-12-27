"""Users router (SPEC §8: GET /users admin, GET /users/{sub})."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_principal, require_admin
from ..db import get_session
from ..models import User
from ..schemas import UserOut

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserOut], dependencies=[Depends(require_admin())])
async def list_users(session: AsyncSession = Depends(get_session)):
    r = await session.execute(select(User).order_by(User.username))
    return r.scalars().all()


@router.get("/{sub}", response_model=UserOut)
async def get_user(sub: str, session: AsyncSession = Depends(get_session),
                  principal=Depends(get_principal)):
    u = (await session.execute(select(User).where(User.sub == sub))).scalar_one_or_none()
    if u is None:
        raise HTTPException(404, "user not found")
    return u