"""Operational observability endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.deps import require_clinician
from backend.models.db_models import User
from backend.services import audit_service, care_team
from backend.services.observability_service import build_observability_snapshot
from backend.services.rate_limit import client_key

# Aggregates messaging and adherence activity. Admins see the platform; a
# clinician sees only their own consenting care team.
router = APIRouter(dependencies=[Depends(require_clinician)])


@router.get("/snapshot")
async def observability_snapshot(request: Request,
                                 user_id: str | None = Query(default=None),
                                 viewer: User = Depends(require_clinician)) -> dict:
    visible = care_team.visible_patient_ids(viewer)
    if user_id is not None and not care_team.can_view(viewer, user_id):
        raise HTTPException(status_code=403, detail="This patient is not on your care team.")
    audit_service.record("clinician.read_observability", actor_id=viewer.id,
                         subject_user_id=user_id, ip=client_key(request))
    if user_id is not None or visible is None:
        return build_observability_snapshot(user_id)
    return build_observability_snapshot(user_ids=visible)
