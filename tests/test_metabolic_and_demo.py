"""
tests/test_metabolic_and_demo.py
================================
Automated test suite for:
1. Postprandial Glucose Curve Simulator & Meal Sequencing
2. Gut Microbiome Plant Biodiversity Index
3. South Asian Cardiometabolic Risk Stratification
4. Instant Meal Swaps
5. Demo Persona Switcher & Seed State Generation
6. Metabolic & Demo API Endpoints
"""
from __future__ import annotations

import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.main import app
from backend.services.metabolic_service import (
    simulate_glucose_curve,
    analyze_gut_plant_diversity,
    calculate_cardiometabolic_risk,
    find_meal_swaps,
)
from backend.services.demo_persona_service import list_personas, activate_persona


@pytest.fixture
def client():
    return TestClient(app)


def test_glucose_curve_sequencing_blunts_peak():
    """
    Sequencing flattens the curve, and by an amount the meal can justify.

    The absolute thresholds this test used to assert (>10 mg/dL, >=25%) were
    reading back the hardcoded `sequenced_reduction = 0.34` that audit item 17
    removed. They were not measuring the model; they were measuring a constant.
    What is asserted now is the direction, the shape, and that the claimed
    effect stays inside the range the cited trials actually report.
    """
    result = simulate_glucose_curve(
        carbs_g=60.0,
        fiber_g=6.0,
        protein_g=18.0,
        fat_g=12.0,
        fasting_glucose_mg_dl=95.0,
    )
    assert result["fasting_baseline_mg_dl"] == 95.0
    assert result["standard_peak_mg_dl"] > result["sequenced_peak_mg_dl"]
    assert result["peak_reduction_mg_dl"] > 0
    assert 0.05 <= result["model_assumptions"]["sequencing_peak_reduction"] <= 0.40
    assert result["model_assumptions"]["sequencing_reduction_basis"]
    assert result["model_assumptions"]["disclaimer"]
    assert len(result["curves"]["standard"]) == len(result["curves"]["sequenced"])
    assert len(result["sequencing_protocol"]) == 3


def test_gut_plant_diversity_counts_categories():
    sample_ingredients = [
        "atta", "ragi", "moong dal", "rajma", "spinach", "methi", "tomato",
        "cucumber", "apple", "papaya", "almonds", "flax seed", "turmeric", "cumin", "ginger"
    ]
    result = analyze_gut_plant_diversity(sample_ingredients)
    assert result["unique_plants_count"] >= 12
    assert result["target_count"] == 30
    assert "Diversity" in result["status_label"]
    assert len(result["category_breakdown"]["Whole Grains"]) >= 2
    assert len(result["category_breakdown"]["Pulses And Legumes"]) >= 2
    assert len(result["category_breakdown"]["Vegetables"]) >= 3


def test_cardiometabolic_risk_calculation():
    # Obese Indian male with prediabetes and high triglycerides
    result = calculate_cardiometabolic_risk(
        bmi=27.5,  # Obese by Asian-Indian cutoff
        age=38,
        gender="male",
        activity_level="sedentary",
        diseases=["Prediabetes", "High Triglycerides"],
        biomarkers={"hba1c": 6.2, "triglycerides": 180.0},
    )
    assert result["metabolic_health_score"] < 70.0
    assert len(result["risk_factors_identified"]) >= 3
    assert any("Asian-Indian Obese" in f["factor"] for f in result["risk_factors_identified"])


def test_meal_swaps_returns_viable_options():
    swaps = find_meal_swaps(
        current_dish_name="Poha with peanuts",
        meal_slot="breakfast",
        target_calories=350.0,
        dietary_preference="vegetarian",
    )
    assert len(swaps) == 3
    for dish in swaps:
        assert dish["slot"] == "breakfast"
        assert "vegetarian" in dish["diet"]
        assert len(dish["recipe_steps"]) >= 2
        assert "why_swap" in dish


def test_demo_persona_activation():
    personas = list_personas()
    assert len(personas) >= 3

    # Activate Rahul Sharma persona
    seeded = activate_persona("metabolic_reversal", target_user_id="test-demo-activation")
    assert seeded["activated"] is True
    assert seeded["user_id"] == "test-demo-activation"
    assert seeded["name"] == "Rahul Sharma"
    assert seeded["days_seeded"] == 14
    assert "calories" in seeded["daily_targets"]


def test_metabolic_and_demo_api_endpoints(client, auth_user):
    user_id, headers = auth_user(client)

    # 1. Glucose simulation
    sim_resp = client.post("/api/metabolic/simulate-glucose", headers=headers, json={
        "carbs_g": 55.0,
        "fiber_g": 8.0,
        "protein_g": 20.0,
        "fat_g": 10.0,
    })
    assert sim_resp.status_code == 200
    sim_data = sim_resp.json()
    assert "curves" in sim_data
    assert sim_data["standard_peak_mg_dl"] > sim_data["sequenced_peak_mg_dl"]

    # 2. Risk assessment
    risk_resp = client.post("/api/metabolic/risk-assessment", headers=headers, json={
        "bmi": 24.2,
        "age": 32,
        "gender": "female",
        "activity_level": "moderately_active",
        "diseases": ["PCOS"],
    })
    assert risk_resp.status_code == 200
    risk_data = risk_resp.json()
    assert "metabolic_health_score" in risk_data

    # 3. Swap meal endpoint on /generate-meal-plan/swap-meal
    swap_resp = client.post("/generate-meal-plan/swap-meal", headers=headers, json={
        "day_name": "Monday",
        "meal_slot": "lunch",
        "current_dish_name": "Rajma rice",
        "target_calories": 500.0,
        "dietary_preference": "vegetarian",
    })
    assert swap_resp.status_code == 200
    swap_data = swap_resp.json()
    assert len(swap_data["alternatives"]) == 3

    # 4. Demo personas endpoint
    demo_list_resp = client.get("/api/demo/personas")
    assert demo_list_resp.status_code == 200
    assert len(demo_list_resp.json()["personas"]) >= 3

    # 5. Direct meal log via chat image router
    log_resp = client.post("/api/chat-image/log-meal", headers=headers, json={
        "user_id": user_id,
        "date": "2026-09-16",
        "meal_type": "lunch",
        "meal_name": "Paneer Bhurji & Phulka",
        "calories": 420.0,
        "protein_g": 22.0,
        "carbs_g": 38.0,
        "fat_g": 18.0,
    })
    assert log_resp.status_code == 200
    assert log_resp.json()["saved"] is True
