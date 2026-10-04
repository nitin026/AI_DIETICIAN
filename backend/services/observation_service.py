"""
services/observation_service.py

Measurements over time: lab results, weight, waist, blood pressure.

The profile held one weight and the latest lab values, overwritten on every
save, and uploaded reports were parsed and thrown away -- so nobody could see
whether HbA1c or weight was moving, which is the first thing a dietitian
reviewing a diabetes plan asks (ADA Standards of Care 2025 s.4; RSSDI 2022).

Each value is one row coded with LOINC, mapping 1:1 to a FHIR R4 Observation
(code.coding[LOINC], valueQuantity{value, unit}, effectiveDateTime) for ABDM.
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from sqlalchemy import select

from backend.models.db_models import Observation
from backend.services.database import SessionLocal

IST = ZoneInfo("Asia/Kolkata")

#: key -> (LOINC code, display name, UCUM unit, plausible range). Ranges match
#: report_parser.PLAUSIBLE_RANGES for the lab values; anything outside is
#: refused rather than charted.
CODES: dict[str, tuple[str, str, str, tuple[float, float]]] = {
    "weight":        ("29463-7", "Body weight", "kg", (10.0, 300.0)),
    "waist":         ("8280-0", "Waist circumference", "cm", (30.0, 250.0)),
    "height":        ("8302-2", "Body height", "cm", (50.0, 250.0)),
    "systolic_bp":   ("8480-6", "Systolic blood pressure", "mm[Hg]", (50.0, 260.0)),
    "diastolic_bp":  ("8462-4", "Diastolic blood pressure", "mm[Hg]", (30.0, 160.0)),
    "fbs":           ("1558-6", "Fasting glucose", "mg/dL", (20.0, 800.0)),
    "hba1c":         ("4548-4", "HbA1c", "%", (3.0, 20.0)),
    "hemoglobin":    ("718-7", "Haemoglobin", "g/dL", (2.0, 25.0)),
    "tsh":           ("3016-3", "TSH", "m[IU]/L", (0.01, 150.0)),
    "cholesterol":   ("2093-3", "Total cholesterol", "mg/dL", (50.0, 800.0)),
    "ldl":           ("2089-1", "LDL cholesterol", "mg/dL", (10.0, 600.0)),
    "hdl":           ("2085-9", "HDL cholesterol", "mg/dL", (5.0, 150.0)),
    "non_hdl":       ("43396-1", "Non-HDL cholesterol", "mg/dL", (10.0, 700.0)),
    "triglycerides": ("2571-8", "Triglycerides", "mg/dL", (10.0, 5000.0)),
    "creatinine":    ("2160-0", "Creatinine", "mg/dL", (0.1, 20.0)),
    "egfr":          ("62238-1", "eGFR", "mL/min/{1.73_m2}", (1.0, 200.0)),
    "potassium":     ("2823-3", "Potassium", "mmol/L", (1.0, 10.0)),
    "alt":           ("1742-6", "ALT (SGPT)", "U/L", (1.0, 2000.0)),
    "ast":           ("1920-8", "AST (SGOT)", "U/L", (1.0, 2000.0)),
    "vitamin_d":     ("62292-8", "25-OH vitamin D", "ng/mL", (1.0, 200.0)),
    "vitamin_b12":   ("2132-9", "Vitamin B12", "pg/mL", (20.0, 5000.0)),
}
_KEY_BY_CODE = {code: key for key, (code, *_rest) in CODES.items()}

#: HealthProfile.labs field -> observation key.
PROFILE_LAB_KEYS = {
    "egfr": "egfr", "serum_potassium": "potassium", "fasting_glucose_mg_dl": "fbs",
    "hba1c_pct": "hba1c", "hemoglobin_g_dl": "hemoglobin",
}

SOURCES = frozenset({"self", "profile", "report", "clinician"})


class ObservationError(ValueError):
    """A value that may not be stored; the message is safe to show."""


def _effective(on: date | None) -> datetime:
    if on is None:
        return datetime.now(timezone.utc)
    if on > datetime.now(IST).date():
        raise ObservationError("A result cannot be dated in the future.")
    # Midday IST: the date stays the same in every zone it is shown in.
    return datetime.combine(on, time(12, 0), tzinfo=IST).astimezone(timezone.utc)


def validate(values: dict[str, float | None]) -> dict[str, float]:
    clean: dict[str, float] = {}
    for key, value in values.items():
        if value is None:
            continue
        if key not in CODES:
            raise ObservationError(f"Unknown measurement '{key}'.")
        low, high = CODES[key][3]
        if not (low <= float(value) <= high):
            raise ObservationError(f"{CODES[key][1]} of {value} {CODES[key][2]} is outside the plausible range.")
        clean[key] = round(float(value), 2)
    return clean


def record(user_id: str, values: dict[str, float | None], source: str,
           on: date | None = None) -> list[dict[str, Any]]:
    """Store each non-null value. Raises ObservationError before writing anything."""
    if source not in SOURCES:
        raise ObservationError(f"Unknown source '{source}'.")
    clean = validate(values)
    if not clean:
        return []
    effective_at = _effective(on)
    rows = []
    with SessionLocal() as db:
        for key, value in clean.items():
            code, name, unit, _ = CODES[key]
            row = Observation(user_id=user_id, code=code, name=name, value=value, unit=unit,
                              effective_at=effective_at, source=source)
            db.add(row)
            rows.append(row)
        db.commit()
        return [to_view(r) for r in rows]


def record_if_changed(user_id: str, values: dict[str, float | None], source: str) -> list[dict[str, Any]]:
    """
    Store only values that differ from the latest of the same kind. Saving the
    profile five times must not draw five identical points on a weight chart.
    """
    latest = latest_values(user_id)
    changed = {k: v for k, v in values.items()
               if v is not None and (k not in latest or abs(latest[k]["value"] - float(v)) > 1e-6)}
    try:
        return record(user_id, changed, source)
    except ObservationError:
        return []  # the profile itself was validated by its own model


def to_view(row: Observation) -> dict[str, Any]:
    eff = row.effective_at if row.effective_at.tzinfo else row.effective_at.replace(tzinfo=timezone.utc)
    return {"key": _KEY_BY_CODE.get(row.code, row.code), "code": row.code, "name": row.name,
            "value": row.value, "unit": row.unit, "source": row.source,
            "effective_at": eff.isoformat(), "date": eff.astimezone(IST).date().isoformat()}


def series(user_id: str, keys: Iterable[str], limit: int = 200) -> dict[str, list[dict[str, Any]]]:
    wanted = [k for k in keys if k in CODES]
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in wanted}
    if not wanted:
        return out
    with SessionLocal() as db:
        rows = db.execute(
            select(Observation)
            .where(Observation.user_id == user_id, Observation.code.in_([CODES[k][0] for k in wanted]))
            .order_by(Observation.effective_at.desc())
        ).scalars().all()
    for row in rows:
        key = _KEY_BY_CODE[row.code]
        if len(out[key]) < limit:
            out[key].append(to_view(row))
    return {k: list(reversed(v)) for k, v in out.items()}


def latest_values(user_id: str) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    with SessionLocal() as db:
        rows = db.execute(
            select(Observation).where(Observation.user_id == user_id)
            .order_by(Observation.effective_at)
        ).scalars().all()
    for row in rows:
        latest[_KEY_BY_CODE.get(row.code, row.code)] = to_view(row)
    return latest


def as_fhir(view: dict[str, Any], patient_ref: str) -> dict[str, Any]:
    """One stored value as a FHIR R4 Observation resource."""
    return {
        "resourceType": "Observation",
        "status": "final",
        "code": {"coding": [{"system": "http://loinc.org", "code": view["code"], "display": view["name"]}]},
        "subject": {"reference": patient_ref},
        "effectiveDateTime": view["effective_at"],
        "valueQuantity": {"value": view["value"], "unit": view["unit"],
                          "system": "http://unitsofmeasure.org", "code": view["unit"]},
    }
