"""Clinical report parsing with Gemini multimodal extraction and local fallbacks."""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any

import httpx
from loguru import logger
from pydantic import BaseModel, Field

from backend.utils.validators import extract_json


class BiomarkerData(BaseModel):
    fbs: float | None = Field(default=None, description="Fasting blood sugar, mg/dL")
    hba1c: float | None = Field(default=None, description="HbA1c, percent")
    hemoglobin: float | None = Field(default=None, description="Hemoglobin, g/dL")
    tsh: float | None = Field(default=None, description="TSH, mIU/L")
    cholesterol: float | None = Field(default=None, description="Total cholesterol, mg/dL")
    ldl: float | None = Field(default=None, description="LDL cholesterol, mg/dL")
    hdl: float | None = Field(default=None, description="HDL cholesterol, mg/dL")
    non_hdl: float | None = Field(default=None, description="Non-HDL cholesterol, mg/dL")
    triglycerides: float | None = Field(default=None, description="Triglycerides, mg/dL")
    creatinine: float | None = Field(default=None, description="Serum creatinine, mg/dL")
    egfr: float | None = Field(default=None, description="Estimated GFR, mL/min/1.73m2")
    potassium: float | None = Field(default=None, description="Serum potassium, mmol/L")
    alt: float | None = Field(default=None, description="ALT / SGPT, U/L")
    ast: float | None = Field(default=None, description="AST / SGOT, U/L")
    vitamin_d: float | None = Field(default=None, description="25-OH vitamin D, ng/mL")
    vitamin_b12: float | None = Field(default=None, description="Vitamin B12, pg/mL")


#: Physiologically plausible ranges, used to reject a misparse rather than pass a
#: nonsense number downstream. A value outside its range is dropped and reported
#: in `extraction_warnings` — "we could not read this" beats a confident wrong
#: figure on a clinical screen.
PLAUSIBLE_RANGES: dict[str, tuple[float, float]] = {
    "fbs": (20.0, 800.0),
    "hba1c": (3.0, 20.0),
    "hemoglobin": (2.0, 25.0),
    "tsh": (0.01, 150.0),
    "cholesterol": (50.0, 800.0),
    "ldl": (10.0, 600.0),
    "hdl": (5.0, 150.0),
    "non_hdl": (10.0, 700.0),
    "triglycerides": (10.0, 5000.0),
    "creatinine": (0.1, 20.0),
    "egfr": (1.0, 200.0),
    "potassium": (1.0, 10.0),
    "alt": (1.0, 2000.0),
    "ast": (1.0, 2000.0),
    "vitamin_d": (1.0, 200.0),
    "vitamin_b12": (20.0, 5000.0),
}


#: Trailing value matcher shared by every pattern.
_VALUE = r"[^\d]{0,30}(\d+(?:\.\d+)?)"

# LIPID PANEL PARSING
# -------------------
# The old total-cholesterol pattern was `(?:total cholesterol|cholesterol)`. The
# bare alternative matches "HDL Cholesterol" and "LDL Cholesterol", and Indian
# lab reports conventionally print those *before* the total — so the first match
# won and HDL was stored as total cholesterol. A patient with TC 232 / LDL 155
# was reported as "cholesterol 38, normal".
#
# The bare form is now guarded by negative lookbehinds for every qualifier that
# can precede it. Each lookbehind is fixed-width, which Python requires.
_NOT_A_FRACTION = r"(?<!hdl )(?<!ldl )(?<!vldl )(?<!non-hdl )(?<!non hdl )"

BIOMARKER_PATTERNS: dict[str, list[str]] = {
    "fbs": [r"\b(?:fbs|fasting blood sugar|fasting glucose|fasting plasma glucose)\b" + _VALUE],
    "hba1c": [r"\b(?:hba1c|hb a1c|glycated haemoglobin|glycated hemoglobin)\b" + _VALUE],
    # `hb` must not swallow the HbA1c line, and must not fire on "hb a1c".
    "hemoglobin": [
        r"\b(?:haemoglobin|hemoglobin)\b(?! a1c)" + _VALUE,
        r"\bhb\b(?! a1c)" + _VALUE,
    ],
    "tsh": [r"\b(?:tsh|thyroid stimulating hormone)\b" + _VALUE],
    "cholesterol": [
        r"\b(?:total cholesterol|cholesterol total|serum cholesterol)\b" + _VALUE,
        _NOT_A_FRACTION + r"\bcholesterol\b" + _VALUE,
    ],
    # `non-hdl` also contains a word-boundaried "hdl", so HDL needs its own guard.
    "ldl": [r"\bldl(?: cholesterol| chol|-c)?\b" + _VALUE],
    "hdl": [r"(?<!non-)(?<!non )\bhdl(?: cholesterol| chol|-c)?\b" + _VALUE],
    "non_hdl": [r"\bnon[- ]hdl(?: cholesterol| chol|-c)?\b" + _VALUE],
    "triglycerides": [r"\b(?:triglycerides|triglyceride|tgl|tg)\b" + _VALUE],
    "creatinine": [r"\b(?:serum creatinine|creatinine)\b" + _VALUE],
    "egfr": [r"\b(?:egfr|e-gfr|estimated gfr|gfr)\b" + _VALUE],
    "potassium": [r"\b(?:potassium|serum potassium|k\+)\b" + _VALUE],
    "alt": [r"\b(?:alt|sgpt|alanine aminotransferase)\b" + _VALUE],
    "ast": [r"\b(?:ast|sgot|aspartate aminotransferase)\b" + _VALUE],
    "vitamin_d": [r"\b(?:vitamin d|25[ -]?oh vitamin d|25[ -]?hydroxy vitamin d)\b" + _VALUE],
    "vitamin_b12": [r"\b(?:vitamin b12|b12|cobalamin)\b" + _VALUE],
}


def infer_conditions(biomarkers: BiomarkerData) -> list[str]:
    """Infer likely conditions from common adult screening thresholds."""
    conditions: list[str] = []
    values = biomarkers.model_dump()

    if (values.get("hba1c") or 0) >= 6.5 or (values.get("fbs") or 0) >= 126:
        conditions.append("Type-2 Diabetes")
    elif (values.get("hba1c") or 0) >= 5.7 or (values.get("fbs") or 0) >= 100:
        conditions.append("Prediabetes")

    if values.get("hemoglobin") is not None and values["hemoglobin"] < 12:
        conditions.append("Anemia")
    if values.get("tsh") is not None and values["tsh"] > 4.5:
        conditions.append("Hypothyroidism")
    if values.get("cholesterol") is not None and values["cholesterol"] >= 200:
        conditions.append("High Cholesterol")
    # LDL-C is the primary treatment target, so it is judged on its own and not
    # inferred from the total.
    if values.get("ldl") is not None and values["ldl"] >= 130:
        conditions.append("High LDL Cholesterol")
    if values.get("hdl") is not None and values["hdl"] < 40:
        conditions.append("Low HDL Cholesterol")
    if values.get("non_hdl") is not None and values["non_hdl"] >= 160:
        conditions.append("High Non-HDL Cholesterol")
    if values.get("triglycerides") is not None and values["triglycerides"] >= 150:
        conditions.append("High Triglycerides")
    if values.get("creatinine") is not None and values["creatinine"] > 1.3:
        conditions.append("Possible Kidney Function Concern")
    if values.get("egfr") is not None and values["egfr"] < 60:
        conditions.append("Reduced Kidney Function (eGFR < 60)")
    if values.get("potassium") is not None and values["potassium"] > 5.5:
        conditions.append("Hyperkalaemia")
    if values.get("potassium") is not None and values["potassium"] < 3.5:
        conditions.append("Hypokalaemia")
    if (values.get("alt") or 0) > 55 or (values.get("ast") or 0) > 48:
        conditions.append("Raised Liver Enzymes")
    if values.get("vitamin_d") is not None and values["vitamin_d"] < 20:
        conditions.append("Vitamin D Deficiency")
    if values.get("vitamin_b12") is not None and values["vitamin_b12"] < 200:
        conditions.append("Vitamin B12 Deficiency")

    return list(dict.fromkeys(conditions))


def biomarker_status(name: str, value: float | None) -> str:
    if value is None:
        return "missing"
    if name == "fbs":
        return "high" if value >= 100 else "normal"
    if name == "hba1c":
        return "high" if value >= 5.7 else "normal"
    if name == "hemoglobin":
        return "low" if value < 12 else "normal"
    if name == "tsh":
        return "high" if value > 4.5 else "normal"
    if name == "cholesterol":
        return "high" if value >= 200 else "normal"
    if name == "ldl":
        return "high" if value >= 130 else "normal"
    if name == "hdl":
        return "low" if value < 40 else "normal"
    if name == "non_hdl":
        return "high" if value >= 160 else "normal"
    if name == "triglycerides":
        return "high" if value >= 150 else "normal"
    if name == "creatinine":
        return "high" if value > 1.3 else "normal"
    if name == "egfr":
        return "low" if value < 60 else "normal"
    if name == "potassium":
        if value > 5.5:
            return "high"
        return "low" if value < 3.5 else "normal"
    if name == "alt":
        return "high" if value > 55 else "normal"
    if name == "ast":
        return "high" if value > 48 else "normal"
    if name == "vitamin_d":
        return "low" if value < 20 else "normal"
    if name == "vitamin_b12":
        return "low" if value < 200 else "normal"
    return "normal"


async def extract_biomarkers_from_file(
    content: bytes,
    filename: str,
    content_type: str | None = None,
    warnings: list[str] | None = None,
) -> BiomarkerData:
    """
    Extract biomarkers using Gemini 2.5 Flash when available, then regex fallback.

    `warnings` collects anything that was read but rejected, so the caller can
    tell the user which values could not be trusted instead of silently omitting
    them.
    """
    content_type = content_type or _guess_mime_type(filename)
    try:
        extracted = await _extract_with_gemini(content, filename, content_type)
    except Exception as exc:
        logger.warning("Gemini report extraction failed ({}); using local fallback.", exc)
        text = _extract_text_locally(content, filename)
        return _extract_with_regex(text, warnings=warnings)

    # The model is not exempt from the plausibility screen.
    cleaned = extracted.model_dump()
    for field, value in list(cleaned.items()):
        if implausible(field, value):
            low, high = PLAUSIBLE_RANGES[field]
            message = (
                f"{field}: ignored the extracted value {value:g}, outside the plausible "
                f"range {low:g}-{high:g}. Check the original report."
            )
            logger.warning(message)
            if warnings is not None:
                warnings.append(message)
            cleaned[field] = None
    return BiomarkerData(**cleaned)


async def _extract_with_gemini(content: bytes, filename: str, content_type: str) -> BiomarkerData:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ValueError("GEMINI_API_KEY is not configured")

    model = os.environ.get("GEMINI_REPORT_MODEL", os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")).strip()
    schema = {field: "number or null" for field in BiomarkerData.model_fields}
    prompt = (
        "Extract only these biomarkers from the attached clinical report. "
        "Return strict JSON with numeric values only, normalized to common Indian lab units "
        "(glucose/cholesterol/triglycerides mg/dL, HbA1c %, hemoglobin g/dL, TSH mIU/L, "
        f"creatinine mg/dL, vitamin D ng/mL, B12 pg/mL). Keys: {json.dumps(schema)}"
    )
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": content_type,
                            "data": base64.b64encode(content).decode("ascii"),
                        }
                    },
                ],
            }
        ],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
        },
    }

    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": key},
            json=payload,
        )
        response.raise_for_status()
        data = response.json()

    raw = "".join(
        part.get("text", "")
        for part in data["candidates"][0]["content"].get("parts", [])
    )
    parsed: Any = extract_json(raw)
    if isinstance(parsed, list):
        parsed = parsed[0] if parsed else {}
    return BiomarkerData(**(parsed or {}))


def _extract_text_locally(content: bytes, filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        try:
            import io
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(content))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            logger.warning("pypdf text extraction failed: {}", exc)
        try:
            import fitz

            with fitz.open(stream=content, filetype="pdf") as doc:
                return "\n".join(page.get_text("text") for page in doc)
        except Exception as exc:
            logger.warning("PyMuPDF text extraction failed: {}", exc)
    try:
        return content.decode("utf-8", errors="ignore")
    except Exception:
        return ""


def implausible(field: str, value: float | None) -> bool:
    """True when a parsed value falls outside its physiologically possible range."""
    if value is None:
        return False
    low, high = PLAUSIBLE_RANGES.get(field, (float("-inf"), float("inf")))
    return not (low <= value <= high)


def _extract_with_regex(text: str, warnings: list[str] | None = None) -> BiomarkerData:
    normalized = re.sub(r"\s+", " ", text.lower())
    values: dict[str, float] = {}
    for field, patterns in BIOMARKER_PATTERNS.items():
        for pattern in patterns:
            match = re.search(pattern, normalized, flags=re.IGNORECASE)
            if not match:
                continue
            value = float(match.group(1))
            if implausible(field, value):
                # Almost always a misparse — a unit column, a reference range, or
                # a neighbouring row. Drop it rather than report it as clinical.
                low, high = PLAUSIBLE_RANGES[field]
                message = (
                    f"{field}: ignored the value {value:g} because it falls outside the "
                    f"plausible range {low:g}-{high:g}. Check the original report."
                )
                logger.warning(message)
                if warnings is not None:
                    warnings.append(message)
                break
            values[field] = value
            break

    # A lipid panel that reports HDL as the total is the classic misparse this
    # module had. Total cholesterol can never be below its own HDL fraction.
    hdl, total = values.get("hdl"), values.get("cholesterol")
    if hdl is not None and total is not None and total < hdl:
        message = (
            f"cholesterol: dropped the value {total:g} because it is below the HDL "
            f"fraction ({hdl:g}), which is impossible. Confirm the total with the report."
        )
        logger.warning(message)
        if warnings is not None:
            warnings.append(message)
        values.pop("cholesterol")

    return BiomarkerData(**values)


def _guess_mime_type(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return "application/pdf"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    return "application/octet-stream"
