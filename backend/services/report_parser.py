"""Clinical report parsing with Gemini multimodal extraction and local fallbacks."""
from __future__ import annotations

import asyncio

import base64
import json
import os
import re
from pathlib import Path
from typing import Any

import httpx
from loguru import logger

from backend.services import gemini_client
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


#: Patterns below match the test NAME only. The value is read by `_read_value`,
#: which skips method/version qualifiers and reads the unit. The old shared
#: matcher took the first number within 30 characters of the name, so
#: "Vitamin D (25-OH): 18" read 25, "TSH 3rd Generation 8.2" read 3, and
#: "eGFR (CKD-EPI 2021) 28" read 2021 (then rejected it).
_VALUE = ""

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
    # Indian labs print both orders: "Fasting Blood Sugar" and "Glucose Fasting (Plasma)".
    "fbs": [r"\b(?:fbs|fbg|fpg|fasting blood sugar|fasting blood glucose|fasting glucose"
            r"|fasting plasma glucose|fasting sugar|glucose,? fasting|blood sugar,? fasting"
            r"|plasma glucose,? fasting)\b" + _VALUE],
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
    "vitamin_d": [r"(?:\b25[ -]?(?:oh|hydroxy)[ -]?(?:vitamin|vit)[ -]?d[23]?\b|\b(?:vitamin|vit)[ .-]?d[23]?\b(?: total)?)" + _VALUE],
    "vitamin_b12": [r"\b(?:vitamin b12|b12|cobalamin)\b" + _VALUE],
}


# ── Reading a value and its unit ────────────────────────────────────────────

#: Text that can sit between a test name and its result and must not be read as
#: the result: bracketed qualifiers, assay generations, methods and years.
_QUALIFIERS = re.compile(
    r"\([^)]{0,40}\)"                                   # (25-OH), (CKD-EPI 2021), (Serum)
    r"|\b\d+(?:st|nd|rd|th)[ -]?gen(?:eration)?\b"       # 3rd generation
    r"|\b(?:ckd[ -]?epi|mdrd|cockcroft[ -]?gault)(?:[ -]?\d{4})?\b"
    r"|\b(?:ultra[ -]?sensitive|hs|serum|plasma|fasting|total|direct|calculated"
    r"|result|value|observed|by|method|hplc|clia|eclia|photometry|enzymatic)\b"
    r"|\b25[ -]?(?:oh|hydroxy)\b"
)
_NUMBER_AND_UNIT = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)\s*"
    r"(mg/dl|mg ?%|mmol/mol|mmol/l|g/dl|g/l|[µu]iu/ml|miu/l|miu/ml|ng/ml|nmol/l|pg/ml"
    r"|pmol/l|[µu]mol/l|meq/l|ml/min|u/l|iu/l|%)?"
)

#: Canonical unit per biomarker and how to convert the units Indian and
#: international labs actually print. Factors: glucose 18.016 mg/dL per
#: mmol/L; cholesterol 38.67; triglycerides 88.57; creatinine 88.4 umol/L
#: per mg/dL; 25-OH vitamin D 2.496 nmol/L per ng/mL; B12 1.355 pg/mL per
#: pmol/L; HbA1c NGSP % = 0.0915 x IFCC mmol/mol + 2.15 (NGSP/IFCC master
#: equation).
_UNITS: dict[str, dict[str, Any]] = {
    "fbs": {"mg/dl": 1.0, "mg%": 1.0, "mg %": 1.0, "mmol/l": 18.016},
    "hba1c": {"%": 1.0, "mmol/mol": lambda v: 0.0915 * v + 2.15},
    "hemoglobin": {"g/dl": 1.0, "g/l": 0.1},
    "tsh": {"uiu/ml": 1.0, "µiu/ml": 1.0, "miu/l": 1.0, "miu/ml": 1.0},
    "cholesterol": {"mg/dl": 1.0, "mmol/l": 38.67},
    "ldl": {"mg/dl": 1.0, "mmol/l": 38.67},
    "hdl": {"mg/dl": 1.0, "mmol/l": 38.67},
    "non_hdl": {"mg/dl": 1.0, "mmol/l": 38.67},
    "triglycerides": {"mg/dl": 1.0, "mmol/l": 88.57},
    "creatinine": {"mg/dl": 1.0, "umol/l": 1 / 88.4, "µmol/l": 1 / 88.4},
    "egfr": {"ml/min": 1.0},
    "potassium": {"mmol/l": 1.0, "meq/l": 1.0},
    "alt": {"u/l": 1.0, "iu/l": 1.0},
    "ast": {"u/l": 1.0, "iu/l": 1.0},
    "vitamin_d": {"ng/ml": 1.0, "nmol/l": 1 / 2.496},
    "vitamin_b12": {"pg/ml": 1.0, "pmol/l": 1.355},
}

#: Without a printed unit some values are ambiguous between unit systems. A
#: glucose of 7 is 7 mmol/L (126 mg/dL), not 7 mg/dL; a cholesterol of 5.2 is
#: mmol/L. Below these, an un-unitted value is refused instead of guessed.
_UNITLESS_MINIMUM = {"fbs": 35.0, "cholesterol": 30.0, "ldl": 15.0, "hdl": 10.0,
                     "non_hdl": 15.0, "triglycerides": 15.0}


def _read_value(field: str, after_label: str, warnings: list[str] | None) -> float | None:
    """Read the result that follows a test name, converting it to the canonical unit."""
    window = _QUALIFIERS.sub(" ", after_label[:90])
    window = window.lstrip(" :=-–\t")
    match = _NUMBER_AND_UNIT.search(window)
    if not match or match.start() > 25:
        return None
    value = float(match.group(1))
    unit = (match.group(2) or "").replace(" ", "")
    unit = {"mg%": "mg/dl"}.get(unit, unit)
    table = _UNITS.get(field, {})
    if unit:
        factor = table.get(unit) or table.get(unit.replace("u", "µ", 1))
        if factor is None:
            if warnings is not None:
                warnings.append(
                    f"{field}: the unit '{unit}' is not one this reader converts, so the "
                    f"value {value:g} was not used. Enter it by hand from the report."
                )
            return None
        return round(factor(value) if callable(factor) else value * factor, 2)
    minimum = _UNITLESS_MINIMUM.get(field)
    if minimum is not None and value < minimum:
        if warnings is not None:
            warnings.append(
                f"{field}: {value:g} has no unit and could be mmol/L or mg/dL, so it was "
                "not used. Enter it by hand from the report."
            )
        return None
    return value


def infer_conditions(
    biomarkers: BiomarkerData, sex: str | None = None, pregnant: bool = False
) -> list[str]:
    """
    Findings to discuss with a doctor, from common adult screening thresholds.

    These are deliberately NOT diagnoses. One fasting glucose of 126 does not
    establish diabetes (ADA requires confirmation) and cannot tell its type;
    a raised TSH may be subclinical and transient. The wording says what the
    number shows and leaves the diagnosis to a clinician (CDSCO SaMD draft
    guidance 2025; Telemedicine Practice Guidelines 2020).
    """
    conditions: list[str] = []
    values = biomarkers.model_dump()

    if (values.get("hba1c") or 0) >= 6.5 or (values.get("fbs") or 0) >= 126:
        conditions.append("Glucose in the diabetes range - needs confirmation by your doctor")
    elif (values.get("hba1c") or 0) >= 5.7 or (values.get("fbs") or 0) >= 100:
        conditions.append("Glucose in the prediabetes range")

    hb = values.get("hemoglobin")
    # WHO 2011 haemoglobin thresholds: men 13, non-pregnant women 12,
    # pregnancy 11 g/dL. Unknown sex uses 12, the lower non-pregnant figure.
    hb_cutoff = 11.0 if pregnant else 13.0 if sex == "male" else 12.0
    if hb is not None and hb < hb_cutoff:
        conditions.append(f"Low haemoglobin (below {hb_cutoff:g} g/dL)")
        if values.get("hba1c") is not None:
            conditions.append(
                "HbA1c can read falsely when haemoglobin is low or with thalassaemia "
                "trait - ask your doctor whether to rely on fasting glucose instead"
            )
    if values.get("tsh") is not None and values["tsh"] > 4.5:
        conditions.append("Raised TSH (thyroid) - discuss with your doctor")
    if values.get("tsh") is not None and values["tsh"] < 0.4:
        conditions.append("Low TSH (thyroid) - discuss with your doctor")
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
    # Creatinine upper reference differs by sex (roughly 1.2 men, 1.0 women).
    creat_cutoff = 1.2 if sex == "male" else 1.0 if sex == "female" else 1.3
    if values.get("creatinine") is not None and values["creatinine"] > creat_cutoff:
        conditions.append("Creatinine above the reference range - ask about kidney function")
    if values.get("egfr") is not None and values["egfr"] < 60:
        conditions.append("Reduced Kidney Function (eGFR < 60)")
    if values.get("potassium") is not None and values["potassium"] > 5.5:
        conditions.append("Hyperkalaemia")
    if values.get("potassium") is not None and values["potassium"] < 3.5:
        conditions.append("Hypokalaemia")
    if (values.get("alt") or 0) > 55 or (values.get("ast") or 0) > 48:
        conditions.append("Raised Liver Enzymes")
    if values.get("vitamin_d") is not None and values["vitamin_d"] < 20:
        conditions.append("Low vitamin D")
    if values.get("vitamin_b12") is not None and values["vitamin_b12"] < 200:
        conditions.append("Low vitamin B12")

    return list(dict.fromkeys(conditions))


def biomarker_status(
    name: str, value: float | None, sex: str | None = None, pregnant: bool = False
) -> str:
    if value is None:
        return "missing"
    if name == "fbs":
        return "high" if value >= 100 else "normal"
    if name == "hba1c":
        return "high" if value >= 5.7 else "normal"
    if name == "hemoglobin":
        cutoff = 11.0 if pregnant else 13.0 if sex == "male" else 12.0
        return "low" if value < cutoff else "normal"
    if name == "tsh":
        if value > 4.5:
            return "high"
        return "low" if value < 0.4 else "normal"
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
        cutoff = 1.2 if sex == "male" else 1.0 if sex == "female" else 1.3
        return "high" if value > cutoff else "normal"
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
    allow_ai: bool = True,
) -> BiomarkerData:
    """
    Extract biomarkers using Gemini 2.5 Flash when available, then regex fallback.

    `warnings` collects anything that was read but rejected, so the caller can
    tell the user which values could not be trusted instead of silently omitting
    them.
    """
    content_type = content_type or _guess_mime_type(filename)
    if not allow_ai:
        # The person has refused AI processing: read the text locally only.
        # PDF parsing is CPU-bound; in a thread it does not stall every request.
        text = await asyncio.to_thread(_extract_text_locally, content, filename)
        return _extract_with_regex(text, warnings=warnings)
    try:
        extracted = await _extract_with_gemini(content, filename, content_type)
    except Exception as exc:
        logger.warning("Gemini report extraction failed ({}); using local fallback.", exc)
        text = await asyncio.to_thread(_extract_text_locally, content, filename)
        return _extract_with_regex(text, warnings=warnings)

    # The model is not exempt from the plausibility screen or the lipid guard.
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
    _drop_total_below_hdl(cleaned, warnings)
    return BiomarkerData(**cleaned)


async def _extract_with_gemini(content: bytes, filename: str, content_type: str) -> BiomarkerData:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ValueError("GEMINI_API_KEY is not configured")

    model = gemini_client.model("GEMINI_REPORT_MODEL")
    schema = {field: {"value": "number or null", "unit": "string as printed or null"}
              for field in BiomarkerData.model_fields}
    prompt = (
        "Extract only these test results from the attached laboratory report. For each, "
        "copy the RESULT exactly as printed and the UNIT exactly as printed. Do not convert "
        "units, do not use the reference range, and use null for anything not present. "
        "Ignore method names and assay generations (e.g. '3rd generation', 'CKD-EPI 2021'). "
        "Return strict JSON with these keys: " + json.dumps(schema)
    )
    if content_type.startswith("image/"):
        # Photographed reports carry EXIF (location, device, time); re-encode
        # without it before the image leaves the server.
        from backend.services.chat_image_service import strip_and_shrink

        content, content_type = strip_and_shrink(content, content_type)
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
            gemini_client.url(model),
            headers=gemini_client.headers(key),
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
    return _from_value_unit_pairs(parsed or {})


def _from_value_unit_pairs(parsed: dict, warnings: list[str] | None = None) -> BiomarkerData:
    """Convert {field: {value, unit}} from the model with the same unit rules as the regex path."""
    values: dict[str, float] = {}
    for field in BiomarkerData.model_fields:
        item = parsed.get(field)
        if isinstance(item, dict):
            raw_value, unit = item.get("value"), item.get("unit")
        else:
            raw_value, unit = item, None
        if raw_value is None:
            continue
        try:
            number = float(raw_value)
        except (TypeError, ValueError):
            continue
        text = f"{number:g} {str(unit).lower()}" if unit else f"{number:g}"
        converted = _read_value(field, text, warnings)
        if converted is not None:
            values[field] = converted
    return BiomarkerData(**values)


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
            value = _read_value(field, normalized[match.end():], warnings)
            if value is None:
                continue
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

    _drop_total_below_hdl(values, warnings)
    return BiomarkerData(**values)


def _drop_total_below_hdl(values: dict, warnings: list[str] | None) -> None:
    """
    A lipid panel that reports HDL as the total is the classic misparse this
    module had. Total cholesterol can never be below its own HDL fraction.
    Applied to the Gemini path as well as the regex path (it was regex-only).
    """
    hdl, total = values.get("hdl"), values.get("cholesterol")
    if hdl is not None and total is not None and total < hdl:
        message = (
            f"cholesterol: dropped the value {total:g} because it is below the HDL "
            f"fraction ({hdl:g}), which is impossible. Confirm the total with the report."
        )
        logger.warning(message)
        if warnings is not None:
            warnings.append(message)
        values["cholesterol"] = None


def _guess_mime_type(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return "application/pdf"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    return "application/octet-stream"
