"""
Doctor and dietitian dashboard endpoints.

Every route reads patient data, so it needs a verified clinician (or an
admin), and a clinician sees only the patients on their care team who have
consented to sharing (services/care_team.py). Each read is audited.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.deps import require_clinician
from backend.models.db_models import User
from backend.services import audit_service, care_team
from backend.services.clinic_dashboard_service import build_clinic_overview, build_patient_dashboard
from backend.services.rate_limit import client_key

router = APIRouter(dependencies=[Depends(require_clinician)])


@router.get("/patient/{user_id}")
async def patient_dashboard(user_id: str, request: Request,
                            viewer: User = Depends(require_clinician)) -> dict:
    if not care_team.can_view(viewer, user_id):
        # 403 whether or not the patient exists: the roster is not discoverable.
        raise HTTPException(status_code=403, detail="This patient is not on your care team.")
    audit_service.record("clinician.read_patient", actor_id=viewer.id, subject_user_id=user_id,
                         ip=client_key(request))
    return build_patient_dashboard(user_id)


@router.get("/overview")
async def clinic_overview(request: Request,
                          user_ids: list[str] | None = Query(default=None),
                          viewer: User = Depends(require_clinician)) -> dict:
    visible = care_team.visible_patient_ids(viewer)
    if visible is not None:
        # A clinician sees their own care team; ids outside it are dropped.
        user_ids = [uid for uid in (user_ids or visible) if uid in set(visible)]
    overview = build_clinic_overview(user_ids, allow_discovery=visible is None)
    audit_service.record("clinician.read_overview", actor_id=viewer.id,
                         detail={"patients": overview["patient_count"]}, ip=client_key(request))
    return overview
