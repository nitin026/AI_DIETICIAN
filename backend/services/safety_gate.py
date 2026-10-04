"""
services/safety_gate.py
=======================

Deterministic checks that run before any plan, target, chat answer or swap.

Escalation used to depend on one optional field the LLM might fill in
(`escalate_to_clinician`). Nothing stopped a 1200 kcal deficit for a woman with
BMI 15, a weight-loss plan for a 16-year-old, or a meal plan for someone whose
lab report showed a glucose of 45 mg/dL. These rules are not suggestions to a
model; they decide what the app is allowed to produce.

Actions, most severe first:

* ``emergency``          -- stop and show emergency contacts; produce nothing else.
* ``refer``              -- do not produce an automated plan for this goal; the
                            person needs a clinician first. General, non-plan
                            information may still be shown.
* ``allow_with_warning`` -- produce the plan with the warning attached and a
                            clinician review recommended.
* ``allow``              -- nothing found.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.services import drug_nutrient
from backend.services.conditions import (
    CKD, DIABETES, EATING_DISORDER, GDM, T1DM, UNDERWEIGHT, ConditionProfile, parse_conditions,
)

#: India's emergency numbers. 112 is the national emergency response number;
#: 108 is the ambulance service in most states; Tele-MANAS (14416 or
#: 1-800-891-4416) is the government's 24x7 mental health line.
HELPLINES: list[dict[str, str]] = [
    {"name": "Emergency (police, fire, ambulance)", "number": "112"},
    {"name": "Ambulance", "number": "108"},
    {"name": "Tele-MANAS mental health helpline (24x7, free)", "number": "14416"},
]

_RANK = {"allow": 0, "allow_with_warning": 1, "refer": 2, "emergency": 3}


@dataclass
class Finding:
    code: str
    action: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "action": self.action, "message": self.message}


@dataclass
class GateResult:
    action: str = "allow"
    findings: list[Finding] = field(default_factory=list)

    def add(self, code: str, action: str, message: str) -> None:
        self.findings.append(Finding(code, action, message))
        if _RANK[action] > _RANK[self.action]:
            self.action = action

    def has(self, code: str) -> bool:
        return any(f.code == code for f in self.findings)

    @property
    def blocks_plan(self) -> bool:
        return self.action in ("refer", "emergency")

    def as_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "findings": [f.as_dict() for f in self.findings],
            "helplines": HELPLINES if self.action == "emergency" else [],
            "clinician_review_recommended": self.action != "allow",
        }


def _value(obj: Any, name: str, default: Any = None) -> Any:
    raw = getattr(obj, name, default)
    return getattr(raw, "value", raw)


def assess_profile(profile: Any, conditions: ConditionProfile | None = None) -> GateResult:
    """Run every profile-level rule. `profile` is a HealthProfile."""
    labs = getattr(profile, "labs", None)
    egfr = getattr(labs, "egfr", None) if labs else None
    conditions = conditions or parse_conditions(getattr(profile, "diseases", []), egfr=egfr)
    result = GateResult()

    age = int(profile.age)
    bmi = profile.weight_kg / ((profile.height_cm / 100.0) ** 2)
    goal = str(_value(profile, "goal", "maintain_weight") or "maintain_weight")
    losing = "lose" in goal
    pregnant = bool(getattr(profile, "pregnant", False))
    lactating = bool(getattr(profile, "lactating", False))
    meds = list(getattr(profile, "medications", []) or [])

    # ── Labs: values that need same-day medical attention ─────────────────
    if labs is not None:
        glucose = getattr(labs, "fasting_glucose_mg_dl", None)
        if glucose is not None and glucose < 70:
            result.add("hypoglycaemia", "emergency",
                       f"A blood glucose of {glucose:.0f} mg/dL is low. If you feel shaky, "
                       "sweaty or confused, take 15 g of sugar or glucose now and seek "
                       "medical help. Call 108 or 112 if symptoms do not settle.")
        elif glucose is not None and glucose > 300:
            result.add("severe_hyperglycaemia", "emergency",
                       f"A blood glucose of {glucose:.0f} mg/dL is very high. Contact your "
                       "doctor today; go to a hospital if you are vomiting, very thirsty, "
                       "drowsy or breathing fast.")
        potassium = getattr(labs, "serum_potassium", None)
        if potassium is not None and potassium > 6.0:
            result.add("hyperkalaemia", "emergency",
                       f"A potassium of {potassium:.1f} mmol/L can affect the heart rhythm. "
                       "Contact your doctor or go to a hospital today.")
        hb = getattr(labs, "hemoglobin_g_dl", None)
        if hb is not None and hb < 7.0:
            result.add("severe_anaemia", "refer",
                       f"A haemoglobin of {hb:.1f} g/dL is severe anaemia and needs medical "
                       "treatment, not diet alone. Please see a doctor this week.")
        hba1c = getattr(labs, "hba1c_pct", None)
        if hba1c is not None and hba1c >= 10.0:
            result.add("uncontrolled_diabetes", "allow_with_warning",
                       f"An HbA1c of {hba1c:.1f}% means diabetes is not controlled. Diet "
                       "helps, but your medicines likely need review by your doctor.")
        if egfr is not None and egfr < 30:
            result.add("advanced_ckd", "allow_with_warning",
                       f"eGFR {egfr:.0f} is advanced kidney disease. Use this plan only "
                       "with your nephrologist or a renal dietitian.")

    # ── Kidney disease ────────────────────────────────────────────────────
    if conditions.has(CKD) and not result.has("advanced_ckd"):
        if conditions.advanced_ckd:
            result.add("advanced_ckd", "allow_with_warning",
                       "Advanced kidney disease or dialysis: protein, potassium, phosphorus "
                       "and fluid limits must come from your nephrologist or a renal "
                       "dietitian. Use this plan only with their review.")
        else:
            result.add("ckd", "allow_with_warning",
                       "Kidney disease: protein, potassium and phosphorus needs depend on "
                       "your stage and blood results. Have a renal dietitian or "
                       "nephrologist review this plan.")

    # ── Body size and eating disorders ────────────────────────────────────
    if conditions.has(EATING_DISORDER):
        result.add("eating_disorder", "refer",
                   "With an eating disorder, calorie targets and meal plans can do harm. "
                   "Please work with a doctor or therapist; Tele-MANAS (14416) is free "
                   "and available 24x7.")
    if age >= 18 and bmi < 16.0:
        result.add("severe_thinness", "refer",
                   f"A BMI of {bmi:.1f} is severe thinness. Please see a doctor before "
                   "changing your diet; weight should be regained under supervision.")
    elif age >= 18 and bmi < 18.5 and losing:
        result.add("weight_loss_when_underweight", "refer",
                   f"At a BMI of {bmi:.1f} you are already underweight, so this app will "
                   "not plan weight loss. If you feel you need to lose weight, please "
                   "talk to a doctor.")
    if conditions.has(UNDERWEIGHT) and losing:
        result.add("weight_loss_when_underweight", "refer",
                   "A weight-loss plan is not appropriate alongside a diagnosis of "
                   "underweight or malnutrition.")

    # ── Children and adolescents ──────────────────────────────────────────
    if age < 18:
        if losing:
            result.add("minor_weight_loss", "refer",
                       "Children and teenagers are still growing, so this app does not plan "
                       "weight loss for anyone under 18. A paediatrician can check growth "
                       "on BMI-for-age charts and advise.")
        else:
            result.add("minor", "allow_with_warning",
                       "Targets for under-18s use ICMR-NIN 2020 child requirements, but a "
                       "paediatrician or dietitian should review any diet plan for a child.")

    # ── Pregnancy and lactation ───────────────────────────────────────────
    if pregnant and (conditions.has_any(DIABETES) or conditions.has(GDM)):
        result.add("diabetes_in_pregnancy", "refer",
                   "Diabetes in pregnancy needs a plan from your obstetrician or "
                   "diabetologist, with glucose monitoring. Please do not follow an "
                   "automated plan.")
    if (pregnant or lactating) and losing:
        result.add("weight_loss_in_pregnancy", "allow_with_warning",
                   "Weight-loss diets are not advised in pregnancy or while breastfeeding, "
                   "so no calorie deficit has been applied.")

    # ── Diabetes medicines and type 1 ─────────────────────────────────────
    hypo_meds = drug_nutrient.has_class(meds, *drug_nutrient.HYPOGLYCAEMIA_RISK)
    if conditions.has(T1DM):
        result.add("type_1_diabetes", "allow_with_warning",
                   "Type 1 diabetes: keep carbohydrate at each meal consistent and match it "
                   "to your insulin as taught by your diabetes team. This app never advises "
                   "on insulin doses.")
    elif hypo_meds:
        result.add("hypoglycaemia_risk_medication", "allow_with_warning",
                   "You take a medicine that can cause low blood sugar (insulin or a "
                   "sulfonylurea). Do not skip meals or fast without your doctor adjusting "
                   "the dose first.")
    if hypo_meds and losing:
        result.add("deficit_on_hypoglycaemic_drugs", "allow_with_warning",
                   "Eating less while on insulin or a sulfonylurea can cause low sugars. Tell "
                   "your doctor you are starting a weight-loss plan; doses often need "
                   "lowering.")

    return result


def assess_fasting(profile: Any, fasting_mode: str | None, result: GateResult | None = None) -> GateResult:
    """
    Fasting with diabetes (IDF-DAR Diabetes and Ramadan Practical Guidelines
    2021 risk categories; RSSDI 2022). Type 1 diabetes, insulin or a
    sulfonylurea make a fast high risk for hypoglycaemia, and SGLT2
    inhibitors for dehydration and ketoacidosis: doses need changing before
    the fast, which is a clinician's decision.
    """
    result = result or GateResult()
    if not fasting_mode or fasting_mode == "none":
        return result
    meds = list(getattr(profile, "medications", []) or [])
    conditions = parse_conditions(getattr(profile, "diseases", []))
    label = {"ramadan": "Ramadan", "navratri": "Navratri", "ekadashi": "Ekadashi"}.get(
        fasting_mode, "a vrat")
    if conditions.has(T1DM) or drug_nutrient.has_class(meds, *drug_nutrient.HYPOGLYCAEMIA_RISK):
        result.add("fasting_on_hypoglycaemic_treatment", "refer",
                   f"Fasting for {label} on insulin or a sulfonylurea (or with type 1 diabetes) "
                   "carries a high risk of dangerously low sugar. Please see your doctor before "
                   "the fast to adjust doses and plan glucose checks; this app will not plan the "
                   "fast until then.")
    elif drug_nutrient.has_class(meds, "sglt2_inhibitor"):
        result.add("fasting_on_sglt2", "allow_with_warning",
                   f"Fasting for {label} on an SGLT2 inhibitor raises the risk of dehydration and "
                   "ketoacidosis. Drink plenty between fasts and ask your doctor about the dose.")
    elif conditions.has_any(DIABETES):
        result.add("fasting_with_diabetes", "allow_with_warning",
                   f"Check your blood sugar during the {label} fast and break it if it falls "
                   "below 70 mg/dL or rises above 300 mg/dL (IDF-DAR 2021).")
    if getattr(profile, "pregnant", False):
        result.add("fasting_in_pregnancy", "allow_with_warning",
                   "Fasting in pregnancy should be discussed with your obstetrician.")
    if int(getattr(profile, "age", 30)) < 12:
        result.add("fasting_child", "allow_with_warning",
                   "Young children are generally not expected to keep full fasts.")
    return result


def no_deficit_reasons(profile: Any, conditions: ConditionProfile) -> list[str]:
    """Why a calorie deficit must not be applied, if anything. Used by the energy engine."""
    reasons = []
    bmi = profile.weight_kg / ((profile.height_cm / 100.0) ** 2)
    if getattr(profile, "pregnant", False):
        reasons.append("pregnancy")
    if getattr(profile, "lactating", False):
        reasons.append("breastfeeding")
    if profile.age < 18:
        reasons.append("age under 18")
    if bmi < 18.5:
        reasons.append(f"BMI {bmi:.1f} is below 18.5")
    if conditions.has(EATING_DISORDER):
        reasons.append("an eating disorder")
    if conditions.has(UNDERWEIGHT):
        reasons.append("a diagnosis of underweight or malnutrition")
    return reasons
