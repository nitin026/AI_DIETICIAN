"""Safety rules for nutrition coaching and food-drug interaction warnings."""
from __future__ import annotations


DISCLAIMER = (
    "This AI nutrition assistant provides general education and meal-planning support. "
    "It does not diagnose, treat, prescribe medication, or replace a qualified clinician."
)


# The interaction table that lived here (seven keywords; "sulfonylurea"
# matched no real drug name) is replaced by services/drug_nutrient.py, which
# the nutrient report also uses, so the two can no longer disagree.


UNSAFE_PATTERNS = (
    "stop medication",
    "quit medicine",
    "replace medicine",
    "cure diabetes",
    "cure hypertension",
    "crash diet",
    "water fast",
    "detox",
)


def medication_warnings(medications: list[str]) -> list[str]:
    from backend.services.drug_nutrient import interaction_notes

    return interaction_notes(medications)


def safety_response_needed(message: str) -> bool:
    lower = message.lower()
    return any(pattern in lower for pattern in UNSAFE_PATTERNS)


def build_safety_prefix(medications: list[str]) -> str:
    notes = medication_warnings(medications)
    if not notes:
        return DISCLAIMER
    joined = " ".join(notes)
    return f"{DISCLAIMER} Safety note: {joined}"