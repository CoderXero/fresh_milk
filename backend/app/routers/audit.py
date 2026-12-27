"""Audit log router (SPEC §8: GET /audit-log admin)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_admin
from ..db import get_session
from ..models import AuditLog

router = APIRouter(prefix="/audit-log", tags=["audit"])


@router.get("", dependencies=[Depends(require_admin())])
async def list_audit(session: AsyncSession = Depends(get_session)):
    r = await session.execute(select(AuditLog).order_by(AuditLog.at.desc()).limit(500))
    rows = r.scalars().all()
    return [{
        "id": a.id, "actor_sub": a.actor_sub, "actor_name": a.actor_name,
        "event": a.event, "detail": a.detail, "at": a.at.isoformat() if a.at else None,
    } for a in rows]