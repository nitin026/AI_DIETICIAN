"""
Phase 4.3: logging what was actually eaten, in household servings.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services.food_composition import find_composition
from backend.services.food_log import catalogue, parse, search


def test_every_catalogue_ingredient_is_in_the_composition_table():
    missing = [(d["id"], i) for d in catalogue() for i in d["ingredients"] if find_composition(i) is None]
    assert missing == []


@pytest.mark.parametrize("text, expected", [
    ("2 roti, 1 katori dal aur 1 glass chaas", [("roti", 2), ("dal", 1), ("chaas", 1)]),
    ("do idli sambar", [("idli", 2), ("sambar", 1)]),
    ("half plate poha", [("poha", 0.5)]),
    ("3 roti 2 katori dal", [("roti", 3), ("dal", 2)]),
    ("दो रोटी और एक कटोरी दाल", [("roti", 2), ("dal", 1)]),
    ("1 masala dosa with coconut chutney", [("masala_dosa", 1), ("coconut_chutney", 1)]),
    ("2 eggs and a cup of chai", [("boiled_egg", 2), ("tea", 1)]),
])
def test_parse_household_language(text, expected):
    result = parse(text)
    assert [(i["dish_id"], i["servings"]) for i in result["items"]] == expected
    assert result["unresolved"] == []


def test_unknown_food_is_reported_not_guessed():
    result = parse("1 plate unobtainium pie")
    assert result["items"] == [] and result["unresolved"] == ["1 plate unobtainium pie"]


def test_roti_nutrition_matches_ifct_atta():
    # 1 roti = 30 g atta (IFCT A019 ~320 kcal/100 g) -> ~96 kcal
    roti = search("roti")[0]
    assert 85 <= roti["per_serving"]["calories"] <= 105


def test_log_endpoint_computes_on_the_server(auth_user):
    client = TestClient(app)
    user_id, headers = auth_user(client)
    resp = client.post("/api/food/log", headers=headers, json={
        "user_id": user_id, "meal_type": "lunch",
        "items": [{"dish_id": "roti", "servings": 2}, {"dish_id": "dal", "servings": 1}]})
    assert resp.status_code == 200
    logged = resp.json()["log"]
    assert 280 < logged["calories"] < 380 and logged["date"]


def test_parse_flags_an_allergen_for_this_user(auth_user):
    from backend.services.storage_service import storage
    client = TestClient(app)
    user_id, headers = auth_user(client)
    storage.upsert_profile(user_id, {"preference_profile": {"allergies": ["peanuts"]}})
    items = client.post("/api/food/parse", headers=headers, json={"text": "1 plate poha"}).json()["items"]
    assert "peanut" in items[0]["warning"]
