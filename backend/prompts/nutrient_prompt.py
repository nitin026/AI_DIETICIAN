"""
prompts/nutrient_prompt.py
==========================

Prompt builder for the Clinical Analyst Agent.

IMPORTANT CHANGE OF ROLE
------------------------
The LLM used to be asked to "refine the daily nutrient targets", and its output
was merged over the computed values. That threw away deterministic,
citation-backed arithmetic and replaced it with whatever the model produced --
the single biggest source of unreliable numbers in the old pipeline.

The numbers are now computed by `backend/services/micronutrient_models.py` and
are AUTHORITATIVE. The LLM's job here is narrow and non-numeric: read the
computed prescription against the retrieved ICMR-NIN passages and add clinical
context, flag anything the deterministic rules could not know from a free-text
condition or medication list, and cite the guideline passages it used.
"""
from __future__ import annotations


NUTRIENT_SYSTEM = """You are a clinical dietitian reviewing an already-computed \
nutrient prescription for an Indian patient.

The numeric targets have ALREADY been derived from published methods \
(ICMR-NIN 2020, FAO/WHO, IOM) using the patient's own body weight, energy \
requirement, protein intake, sex, age and diet type. They are correct and you \
must NOT restate, recalculate, second-guess or output any of them.

Your job is the part arithmetic cannot do:
  - spot clinically important interactions between the patient's conditions, \
medications and this diet that a rule table would miss
  - flag anything that needs a doctor, not a meal plan
  - ground your comments in the supplied ICMR-NIN passages

Rules:
  - Respond with ONLY a valid JSON object. No markdown fences, no preamble.
  - Do NOT output nutrient values or a daily_targets object.
  - Do NOT recommend, adjust, start or stop any medication.
  - Do NOT suggest supplements at specific doses; say "discuss with your \
doctor" instead.
  - Keep every string under 200 characters and write plainly, for a patient.
  - If you have nothing useful to add for a field, return an empty list."""


def build_nutrient_prompt(
    *,
    health_summary: dict,
    baseline_nutrients: dict,
    icmr_context: list[str],
) -> str:
    context_text = "\n---\n".join(icmr_context) if icmr_context else "No context retrieved."

    targets = baseline_nutrients.get("daily_targets", {})
    macro_view = {
        k: targets.get(k)
        for k in ("calories", "protein_g", "carbs_g", "fat_g", "fiber_g", "water_ml")
    }
    flagged = {
        k: targets.get(k)
        for k in ("sodium_mg", "potassium_mg", "iron_mg", "calcium_mg",
                  "vitamin_b12_mcg", "vitamin_d_iu", "phosphorus_mg")
        if targets.get(k) is not None
    }

    return f"""
### Patient Health Summary
{health_summary}

### Computed Energy and Macro Prescription (AUTHORITATIVE - do not alter)
{macro_view}

### Clinically Sensitive Micronutrient Targets (AUTHORITATIVE - do not alter)
{flagged}

### Adjustments Already Applied by the Deterministic Engine
disease: {baseline_nutrients.get('disease_notes', [])}
medication: {baseline_nutrients.get('medication_interactions', [])}
lifestyle: {baseline_nutrients.get('lifestyle_notes', [])}

### Relevant ICMR-NIN 2024 Guideline Passages
{context_text}

### Task
Review the above and return ONLY this JSON:

{{
  "clinical_commentary": [
    "<a specific, non-obvious observation about THIS patient's combination of \
conditions, medications and diet. Skip anything already covered above.>"
  ],
  "disease_notes": [
    "<additional condition-specific dietary guidance not already listed>"
  ],
  "medication_interactions": [
    "<additional food-drug interaction not already listed>"
  ],
  "deficiency_risks": [
    "<a nutrient this patient is realistically at risk of falling short on, \
and why - e.g. diet type, absorption, medication, life stage>"
  ],
  "escalate_to_clinician": [
    "<anything here that needs a doctor or dietitian rather than a meal plan, \
or an empty list>"
  ],
  "icmr_references": [
    "<short paraphrase of the guideline passage you relied on>"
  ]
}}
"""
