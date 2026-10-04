"""
Quality Control Service for evaluating LLM outputs.

What changed (Oct 2026 audit, Phase 3.4)
----------------------------------------
* `_check_nutrition` did `float(totals.get(macro, 0))`. A day with an
  uncomputable meal has `None` totals, so it raised TypeError; the caller
  did not catch it and the whole LLM day was replaced by the template.
  Missing totals now count against the score instead of crashing.
* It scored every macro, one point per 5% deviation. Macros are computed
  from the food and legitimately differ from targets (see meal_planner), so
  this forced up to three regenerations a day chasing an impossible split.
  Energy is scored; macro gaps are reported elsewhere.
* The LLM critic could not see the user -- not their allergies, diet or
  conditions -- and when it failed it scored 10/10, passing anything. It now
  receives the constraints, and a failed critique is treated as "not
  verified", never as a pass.
* Food-group coverage (ICMR My Plate) is scored deterministically.
"""
import json

from loguru import logger
from pydantic import BaseModel, Field

from backend.prompts.critic_prompts import CHAT_CRITIC_SYSTEM, MEAL_PLAN_CRITIC_SYSTEM
from backend.services import llm_service

MEAL_KEYS = ["breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner"]
#: Score above which a day is accepted without regeneration.
PASS_SCORE = 8.0
#: Ceiling on the final score when the LLM critique could not be obtained.
UNVERIFIED_CEILING = 7.5


class CritiqueReport(BaseModel):
    score: float = Field(..., description="Score from 0 to 10")
    missing_requirements: list[str] = Field(default_factory=list, description="List of unmet requirements or safety issues")
    suggested_edits: list[str] = Field(default_factory=list, description="Suggestions for fixing the issues")
    llm_verified: bool = True


def _check_energy(meal_plan: dict, daily_targets: dict) -> tuple[float, list[str]]:
    """10 within ±10% of the energy target, falling to 0 at ±35%; None scores 3."""
    target = float((daily_targets or {}).get("calories") or 0)
    if target <= 0:
        return 10.0, []
    actual = (meal_plan.get("daily_totals") or {}).get("calories")
    if actual is None:
        return 3.0, ["Some meals could not be matched to the food database, so the day's energy is unknown."]
    deviation = abs(float(actual) - target) / target
    if deviation <= 0.10:
        return 10.0, []
    score = max(0.0, 10.0 * (1 - (deviation - 0.10) / 0.25))
    return score, [f"Day energy {float(actual):.0f} kcal is {deviation:.0%} from the {target:.0f} kcal target."]


# Kept for callers and tests that imported it; energy only now.
def _check_nutrition(meal_plan: dict, daily_targets: dict) -> float:
    return _check_energy(meal_plan, daily_targets)[0]


def _check_completeness(meal_plan: dict) -> float:
    valid = sum(1 for m in MEAL_KEYS if isinstance(meal_plan.get(m), dict) and meal_plan[m].get("ingredients"))
    return (valid / len(MEAL_KEYS)) * 10.0


def _check_variety(meal_plan: dict, used_ingredients: list[str]) -> float:
    if not used_ingredients:
        return 10.0
    current = [item.strip().lower() for m in MEAL_KEYS if isinstance(meal_plan.get(m), dict)
               for item in meal_plan[m].get("ingredients", []) if isinstance(item, str)]
    previous = [item.strip().lower() for item in used_ingredients if isinstance(item, str)]
    freq: dict[str, int] = {}
    for item in previous + current:
        freq[item] = freq.get(item, 0) + 1
    deduction = sum(0.5 for item in current if freq[item] > 3)
    return max(0.0, 10.0 - deduction)


def _check_food_groups(meal_plan: dict, daily_targets: dict) -> tuple[float, list[str]]:
    """ICMR My Plate coverage: 10 when every group is adequate, minus 1.5 per low group."""
    from backend.services import my_plate

    coverage = my_plate.day_coverage(
        {key: meal_plan.get(key) for key in MEAL_KEYS if isinstance(meal_plan.get(key), dict)},
        float((daily_targets or {}).get("calories") or 2000),
    )
    low = [name for name, row in coverage["groups"].items()
           if row["status"] in ("low", "over") and name != "green_leafy"]
    score = max(0.0, 10.0 - 1.5 * len(low))
    notes = [f"Food group short of ICMR My Plate: {name.replace('_', ' ')}." for name in low]
    return score, notes + coverage["notes"]


async def critique_meal_plan(
    meal_plan_json: dict,
    daily_targets: dict = None,
    used_ingredients: list[str] = None,
    constraints: dict | None = None,
) -> CritiqueReport:
    """
    Score one generated day out of 10: deterministic checks plus an LLM review
    that is told the user's constraints.
    """
    energy_score, energy_notes = _check_energy(meal_plan_json, daily_targets or {})
    groups_score, group_notes = _check_food_groups(meal_plan_json, daily_targets or {})
    completeness_score = _check_completeness(meal_plan_json)
    variety_score = _check_variety(meal_plan_json, used_ingredients or [])
    deterministic = (0.35 * energy_score + 0.30 * groups_score
                     + 0.20 * completeness_score + 0.15 * variety_score)

    dishes = {key: {"name": meal_plan_json[key].get("name"), "ingredients": meal_plan_json[key].get("ingredients")}
              for key in MEAL_KEYS if isinstance(meal_plan_json.get(key), dict)}
    prompt = (
        "Evaluate this one-day Indian meal plan for the person described.\n\n"
        f"<constraints>\n{json.dumps(constraints or {}, ensure_ascii=False)}\n</constraints>\n\n"
        f"<meal_plan>\n{json.dumps(dishes, ensure_ascii=False)}\n</meal_plan>\n\n"
        "Check: nothing from never_serve; suitable for the conditions and diet; realistic Indian "
        "dishes; varied; balanced across cereals/millets, pulses, vegetables, milk and fruit. "
        "Return JSON with 'score' (0-10), 'missing_requirements' and 'suggested_edits'."
    )
    missing: list[str] = energy_notes + group_notes
    edits: list[str] = []
    llm_score = None
    try:
        result = await llm_service.generate_json(prompt, system=MEAL_PLAN_CRITIC_SYSTEM, task="meal_plan")
        if isinstance(result, list):
            result = result[0] if result else {}
        llm_score = float(result.get("score"))
        missing += [str(m) for m in result.get("missing_requirements", [])]
        edits = [str(e) for e in result.get("suggested_edits", [])]
    except Exception as exc:  # noqa: BLE001 - a missing review is "unverified", not "passed"
        logger.warning(f"Meal-plan critique unavailable: {exc}")

    if llm_score is None:
        final = min(deterministic, UNVERIFIED_CEILING)
        missing.append("The plan could not be reviewed by the quality checker.")
    else:
        final = 0.6 * deterministic + 0.4 * max(0.0, min(10.0, llm_score))
    return CritiqueReport(
        score=round(final, 1),
        missing_requirements=list(dict.fromkeys(missing)),
        suggested_edits=edits,
        llm_verified=llm_score is not None,
    )


async def critique_chat_response(chat_text: str, ehr_context: dict) -> CritiqueReport:
    """Uses the LLM to score the chat out of 10. A failed critique is never a pass."""
    prompt = (
        f"Patient EHR Context:\n{json.dumps(ehr_context, indent=2)}\n\n"
        f"AI Coach Response:\n{chat_text}\n\n"
        "Please evaluate the AI Coach Response based on the context provided. "
        "Return your critique as a JSON object with 'score', 'missing_requirements', and 'suggested_edits'."
    )
    try:
        result = await llm_service.generate_json(prompt, system=CHAT_CRITIC_SYSTEM, task="chat")
        if isinstance(result, list):
            result = result[0]
        return CritiqueReport(**result)
    except Exception as e:
        logger.error(f"Failed to critique chat response: {e}")
        return CritiqueReport(
            score=0.0, missing_requirements=["Critique unavailable."], suggested_edits=[],
            llm_verified=False,
        )
