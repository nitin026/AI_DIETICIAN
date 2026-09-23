"""Operational observability endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from backend.deps import require_clinician

from backend.services.observability_service import build_observability_snapshot

# Aggregates every user's messaging and adherence activity.
router = APIRouter(dependencies=[Depends(require_clinician)])


@router.get("/snapshot")
async def observability_snapshot(user_id: str | None = Query(default=None)) -> dict:
    return build_observability_snapshot(user_id)
