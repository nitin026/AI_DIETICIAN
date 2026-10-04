"""
Phase 2.7 (ICMR My Plate coverage) and fasting safety.

My Plate targets are the DGI 2024 Figure 1.3 / Table 1.2a raw weights for a
2000 kcal vegetarian day; they are written here as numbers, not read from the
module under test.
"""
from __future__ import annotations

import pytest

from backend.models.request_models import HealthProfile
from backend.prompts.meal_prompt import build_single_day_prompt
from backend.services import my_plate
from backend.services.safety_gate import assess_fasting


def _meal(portions: dict) -> dict:
    return {"portions_g": portions}


def test_a_balanced_day_meets_my_plate():
    day = {
        "breakfast": _meal({"ragi": 80, "milk": 200}),
        "lunch": _meal({"rice": 100, "toor dal": 45, "spinach": 100, "oil": 10, "curd": 100}),
        "evening_snack": _meal({"banana": 100, "peanut": 35}),
        "dinner": _meal({"atta": 80, "moong dal": 40, "cauliflower": 150, "carrot": 150, "oil": 10}),
    }
    result = my_plate.day_coverage(day, 2000)
    groups = result["groups"]
    assert groups["cereals_and_millets"]["target_g"] == 250
    assert groups["pulses"]["target_g"] == 85
    assert groups["milk"]["target_g"] == 300
    assert groups["vegetables"]["target_g"] == 400
    assert all(row["status"] == "ok" for row in groups.values()), groups
    assert result["millet_share_of_cereals"] == pytest.approx(80 / 260, abs=0.01)


def test_a_rice_heavy_day_is_flagged():
    day = {"lunch": _meal({"rice": 250, "oil": 20}), "dinner": _meal({"rice": 150, "oil": 20})}
    result = my_plate.day_coverage(day, 2000)
    assert result["groups"]["vegetables"]["status"] == "low"
    assert result["groups"]["fats_oils"]["status"] == "over"
    assert any("millets" in note for note in result["notes"])


def test_vegetable_minimum_does_not_shrink_with_energy():
    result = my_plate.day_coverage({"lunch": _meal({"rice": 100})}, 1400)
    assert result["groups"]["vegetables"]["target_g"] == 400
    assert result["groups"]["cereals_and_millets"]["target_g"] == pytest.approx(250 * 0.7, abs=1)


def test_non_veg_day_uses_the_non_vegetarian_plate():
    result = my_plate.day_coverage({"lunch": _meal({"chicken": 70, "rice": 100})}, 2000)
    assert result["groups"]["egg_meat_fish"]["target_g"] == 70
    assert result["groups"]["pulses"]["target_g"] == 55


def _health(**kw):
    base = dict(age=45, gender="male", height_cm=170, weight_kg=72, activity_level="sedentary")
    base.update(kw)
    return HealthProfile(**base)


@pytest.mark.parametrize("meds, diseases, action", [
    (["Glycomet GP 2"], ["type 2 diabetes"], "refer"),     # sulfonylurea
    (["Lantus"], ["type 2 diabetes"], "refer"),            # insulin
    ([], ["type 1 diabetes"], "refer"),
    (["dapagliflozin"], ["type 2 diabetes"], "allow_with_warning"),
    (["metformin"], ["type 2 diabetes"], "allow_with_warning"),
    ([], [], "allow"),
])
def test_fasting_with_diabetes_follows_idf_dar_risk(meds, diseases, action):
    for mode in ("ramadan", "navratri"):
        assert assess_fasting(_health(medications=meds, diseases=diseases), mode).action == action


def test_no_fasting_means_no_fasting_findings():
    assert assess_fasting(_health(medications=["insulin"]), "none").findings == []


def test_meal_plan_refuses_a_fast_on_insulin(auth_user):
    from fastapi.testclient import TestClient
    from backend.main import app
    client = TestClient(app)
    _, headers = auth_user(client)
    body = {
        "health_profile": dict(age=50, gender="male", height_cm=170, weight_kg=72,
                               activity_level="sedentary", diseases=["type 2 diabetes"],
                               medications=["insulin glargine"]),
        "preference_profile": {"dietary_preference": "vegetarian", "fasting_mode": "ramadan"},
    }
    resp = client.post("/generate-meal-plan", json=body, headers=headers)
    assert resp.status_code == 409
    assert "insulin" in resp.json()["detail"]["message"]


def test_prompt_carries_exclusions_fasting_and_my_plate():
    prompt = build_single_day_prompt(
        day_name="Monday", day_number=1, daily_targets={"calories": 1800},
        health_profile={}, medication_warnings=[], preference_profile={}, price_context={},
        used_meals=[], icmr_context=[], avoid=["peanut", "dairy"], fasting="navratri",
    )
    assert "NEVER INCLUDE" in prompt and "peanut" in prompt
    assert "NAVRATRI" in prompt and "sendha namak" in prompt
    assert "My Plate for the Day" in prompt and "millet" in prompt


def test_name_is_not_sent_to_the_meal_model(monkeypatch):
    import asyncio
    from backend.agents.meal_planner import MealPlannerAgent
    from backend.models.request_models import PreferenceProfile
    from backend.services import llm_service

    seen = {}

    async def fake_generate_json(prompt, **kwargs):
        seen["prompt"] = prompt
        raise RuntimeError("stop")

    monkeypatch.setattr(llm_service, "generate_json", fake_generate_json)
    health = _health(name="Priya Sharma", occupation="Bank manager at SBI Andheri")
    with pytest.raises(RuntimeError):
        asyncio.run(MealPlannerAgent()._generate_day(
            day_name="Monday", day_number=1, daily_targets={"calories": 1800},
            health_profile=health, preference_profile=PreferenceProfile(),
            icmr_context=[], used_meals=[], used_ingredients=[]))
    assert "Priya" not in seen["prompt"] and "SBI" not in seen["prompt"]


# ── Meal critic (3.4) ───────────────────────────────────────────────────────

def _critic_day(calories):
    meals = {key: {"name": "Dal rice", "ingredients": ["toor dal", "rice"],
                   "portions_g": {"toor dal": 40, "rice": 60}}
             for key in ("breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner")}
    return {**meals, "daily_totals": {"calories": calories, "protein_g": None}}


def test_critic_does_not_crash_on_unresolved_totals(monkeypatch):
    import asyncio
    from backend.services import llm_service
    from backend.services.quality_control_service import critique_meal_plan

    async def fake(*args, **kwargs):
        return {"score": 9, "missing_requirements": [], "suggested_edits": []}

    monkeypatch.setattr(llm_service, "generate_json", fake)
    report = asyncio.run(critique_meal_plan(_critic_day(None), {"calories": 1800}, []))
    assert any("energy is unknown" in m for m in report.missing_requirements)


def test_critic_failure_is_not_a_pass(monkeypatch):
    import asyncio
    from backend.services import llm_service
    from backend.services.quality_control_service import PASS_SCORE, critique_meal_plan

    async def broken(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(llm_service, "generate_json", broken)
    report = asyncio.run(critique_meal_plan(_critic_day(1800), {"calories": 1800}, []))
    assert report.llm_verified is False
    assert report.score < PASS_SCORE


def test_critic_is_told_the_constraints(monkeypatch):
    import asyncio
    from backend.services import llm_service
    from backend.services.quality_control_service import critique_meal_plan

    seen = {}

    async def fake(prompt, **kwargs):
        seen["prompt"] = prompt
        return {"score": 9}

    monkeypatch.setattr(llm_service, "generate_json", fake)
    asyncio.run(critique_meal_plan(_critic_day(1800), {"calories": 1800}, [],
                                   {"never_serve": ["peanut"], "conditions": ["CKD"]}))
    assert "peanut" in seen["prompt"] and "CKD" in seen["prompt"]
