"""Endpoints for lab report biomarker extraction."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from backend.deps import current_user_id
from backend.services.rate_limit import limit
from backend.services.storage_service import storage
from backend.services.uploads import LIMITS, read_limited, sniff

from backend.services.report_parser import biomarker_status, extract_biomarkers_from_file, infer_conditions

# Lab reports are PHI and extraction burns a paid OCR quota: authenticate first.
router = APIRouter(dependencies=[Depends(current_user_id)])

SUPPORTED_TYPES = {"application/pdf", "image/png", "image/jpeg"}


@router.post("/upload-report")
async def upload_report(
    file: UploadFile = File(...),
    user_id: str = limit("report_upload"),
) -> dict:
    content = await read_limited(file, LIMITS["report"])
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded report is empty.")
    # Trust the bytes, not the filename or the declared type.
    content_type = sniff(content)
    if content_type not in SUPPORTED_TYPES:
        raise HTTPException(status_code=415, detail="Upload a PDF, PNG, JPG, or JPEG lab report.")

    warnings: list[str] = []
    from backend.services import consent_service

    biomarkers = await extract_biomarkers_from_file(
        content, file.filename or "report", content_type, warnings=warnings,
        allow_ai=consent_service.has(user_id, "ai_processing"),
    )
    biomarker_dict = biomarkers.model_dump()
    # Haemoglobin and creatinine thresholds depend on sex and pregnancy.
    health = (storage.get_profile(user_id) or {}).get("health_profile") or {}
    sex = health.get("gender")
    pregnant = bool(health.get("pregnant"))
    return {
        "filename": file.filename,
        "biomarkers": biomarker_dict,
        "statuses": {
            name: biomarker_status(name, value, sex=sex, pregnant=pregnant)
            for name, value in biomarker_dict.items()
        },
        # Findings to discuss, not diagnoses: the frontend shows them and lets
        # the user decide, rather than ticking condition boxes for them.
        "findings": infer_conditions(biomarkers, sex=sex, pregnant=pregnant),
        "inferred_conditions": [],
        # The subset HealthProfile.labs accepts, so the safety gate and the
        # kidney rules can use measured values (eGFR, potassium, glucose, Hb).
        "labs_for_profile": {
            "egfr": biomarker_dict.get("egfr"),
            "serum_potassium": biomarker_dict.get("potassium"),
            "fasting_glucose_mg_dl": biomarker_dict.get("fbs"),
            "hba1c_pct": biomarker_dict.get("hba1c"),
            "hemoglobin_g_dl": biomarker_dict.get("hemoglobin"),
        },
        # Values that were read but rejected as implausible or self-contradictory.
        # Showing them is the difference between "we could not read this" and a
        # confidently wrong number on a clinical screen.
        "extraction_warnings": warnings,
        "disclaimer": "Automated extraction can be wrong. Confirm values with the original report and a clinician.",
    }
