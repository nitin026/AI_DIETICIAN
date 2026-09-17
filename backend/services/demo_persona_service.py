"""
services/demo_persona_service.py
================================
Investor Pitch Demo Personas & Instant State Generator.
Pre-populates full clinical profiles, lab biomarkers, 14 days of adherence logs,
7-day meal plans, and coach conversation histories for venture fundraising demonstrations.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from backend.services.nutrition_service import compute_baseline_nutrients
from backend.services.storage_service import storage
from backend.models.request_models import HealthProfile, PreferenceProfile, FitnessGoal, DietaryPreference, BudgetPreference, CookingSkill


PERSONAS: dict[str, dict[str, Any]] = {
    "metabolic_reversal": {
        "id": "metabolic_reversal",
        "title": "Rahul Sharma (Metabolic Syndrome & Prediabetes)",
        "tagline": "34yo Tech Lead · Prediabetes · Fatty Liver · Weight Loss Goal",
        "user_id": "demo-rahul-metabolic",
        "name": "Rahul Sharma",
        "email": "rahul.sharma@startup-demo.com",
        "health_profile": {
            "name": "Rahul Sharma",
            "age": 34,
            "gender": "male",
            "height_cm": 174.0,
            "weight_kg": 78.0,
            "occupation": "Software Architect (Desk job)",
            "activity_level": "sedentary",
            "goal": "lose_weight",
            "diseases": ["Prediabetes", "High Triglycerides", "Fatty Liver (NAFLD)"],
            "medications": ["Metformin 500mg"],
            "addictions": {"smoking": "never", "alcohol": "monthly", "tobacco": "never"},
            "bmr_equation": "icmr_nin_who_fao_unu",
            "pregnant": False,
            "lactating": False,
        },
        "preference_profile": {
            "dietary_preference": "vegetarian",
            "regional_cuisine": "North Indian",
            "budget": "medium",
            "cooking_skill": "intermediate",
            "likes": ["Paneer", "Rajma", "Dal Makhani (low butter)", "Moong Cheela", "Kadhi", "Bhindi", "Roasted Makhana"],
            "dislikes": ["Karela", "Raw Bitter Gourd"],
            "allergies": [],
            "pantry_ingredients": ["Atta", "Brown Rice", "Moong Dal", "Toor Dal", "Paneer", "Spinach", "Tomatoes", "Onions", "Mustard Oil", "Cumin", "Turmeric"],
        },
        "biomarkers": {
            "fbs": 114.0,
            "hba1c": 6.1,
            "hemoglobin": 14.8,
            "tsh": 2.6,
            "cholesterol": 218.0,
            "triglycerides": 192.0,
            "creatinine": 0.95,
            "vitamin_d": 16.5,
            "vitamin_b12": 240.0,
        },
    },

    "vegan_athlete": {
        "id": "vegan_athlete",
        "title": "Ananya Sen (The Vegan Marathon Runner)",
        "tagline": "27yo Runner · 100% Plant-based · Bioavailability & High-Protein Recovery",
        "user_id": "demo-ananya-vegan",
        "name": "Ananya Sen",
        "email": "ananya.sen@startup-demo.com",
        "health_profile": {
            "name": "Ananya Sen",
            "age": 27,
            "gender": "female",
            "height_cm": 166.0,
            "weight_kg": 55.0,
            "occupation": "Fitness Consultant & Runner",
            "activity_level": "very_active",
            "goal": "gain_muscle",
            "diseases": ["Vitamin B12 Deficiency"],
            "medications": [],
            "addictions": {"smoking": "never", "alcohol": "never", "tobacco": "never"},
            "bmr_equation": "mifflin_st_jeor",
            "pregnant": False,
            "lactating": False,
        },
        "preference_profile": {
            "dietary_preference": "vegan",
            "regional_cuisine": "Bengali & Pan-Indian",
            "budget": "medium",
            "cooking_skill": "advanced",
            "likes": ["Tofu", "Soya Chunks", "Sprouts", "Ragi", "Lentil Stew", "Chia Seeds", "Peanut Butter"],
            "dislikes": ["Dairy milk", "Paneer"],
            "allergies": ["Lactose"],
            "pantry_ingredients": ["Tofu", "Soya chunks", "Black chana", "Ragi flour", "Oats", "Flax seeds", "Mustard oil", "Spinach", "Green peas"],
        },
        "biomarkers": {
            "fbs": 86.0,
            "hba1c": 5.1,
            "hemoglobin": 13.1,
            "tsh": 1.9,
            "cholesterol": 164.0,
            "triglycerides": 88.0,
            "creatinine": 0.82,
            "vitamin_d": 32.0,
            "vitamin_b12": 178.0,
        },
    },

    "healthy_aging": {
        "id": "healthy_aging",
        "title": "Sunita Patel (Active Aging & Bone Vitality)",
        "tagline": "63yo Teacher · Mild Hypertension · Osteopenia · Sodium & Calcium Optimized",
        "user_id": "demo-sunita-aging",
        "name": "Sunita Patel",
        "email": "sunita.patel@startup-demo.com",
        "health_profile": {
            "name": "Sunita Patel",
            "age": 63,
            "gender": "female",
            "height_cm": 158.0,
            "weight_kg": 61.0,
            "occupation": "Retired Principal",
            "activity_level": "lightly_active",
            "goal": "maintain_weight",
            "diseases": ["Hypertension", "Osteoporosis", "Vitamin D Deficiency"],
            "medications": ["Telmisartan 40mg", "Calcium + D3 500mg"],
            "addictions": {"smoking": "never", "alcohol": "never", "tobacco": "never"},
            "bmr_equation": "icmr_nin_who_fao_unu",
            "pregnant": False,
            "lactating": False,
        },
        "preference_profile": {
            "dietary_preference": "vegetarian",
            "regional_cuisine": "Gujarati & Pan-Indian",
            "budget": "medium",
            "cooking_skill": "intermediate",
            "likes": ["Moong Khichdi", "Methi Thepla (low oil)", "Curd", "Lauki Kofta (steamed)", "Sprouts Chaat"],
            "dislikes": ["Excess fried food", "Papad with heavy soda"],
            "allergies": [],
            "pantry_ingredients": ["Jowar", "Bajra", "Yellow Moong", "Curd", "Sesame seeds", "Fenugreek", "Bottle gourd", "Rock salt"],
        },
        "biomarkers": {
            "fbs": 94.0,
            "hba1c": 5.4,
            "hemoglobin": 12.6,
            "tsh": 3.1,
            "cholesterol": 195.0,
            "triglycerides": 134.0,
            "creatinine": 0.88,
            "vitamin_d": 18.0,
            "vitamin_b12": 310.0,
        },
    },
}


def list_personas() -> list[dict[str, Any]]:
    """Return summary metadata for all demo personas."""
    return [
        {
            "id": p["id"],
            "title": p["title"],
            "tagline": p["tagline"],
            "user_id": p["user_id"],
            "name": p["name"],
            "email": p["email"],
            "goal": p["health_profile"]["goal"],
            "diet": p["preference_profile"]["dietary_preference"],
            "cuisine": p["preference_profile"]["regional_cuisine"],
        }
        for p in PERSONAS.values()
    ]


def activate_persona(persona_id: str, target_user_id: str | None = None) -> dict[str, Any]:
    """
    Populates full realistic state for the selected persona.
    """
    persona = PERSONAS.get(persona_id)
    if not persona:
        persona = PERSONAS["metabolic_reversal"]

    active_user_id = target_user_id or persona["user_id"]

    # 1. Compute deterministic nutrition prescription
    h_model = HealthProfile(**persona["health_profile"])
    p_model = PreferenceProfile(**persona["preference_profile"])
    baseline = compute_baseline_nutrients(h_model, p_model)

    daily_targets = baseline["daily_targets"]

    # 2. Build 7-day Meal Plan
    cal = daily_targets.get("calories", 1800)
    prot = daily_targets.get("protein_g", 70)
    carb = daily_targets.get("carbs_g", 230)
    fat = daily_targets.get("fat_g", 55)

    days_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    is_vegan = persona["preference_profile"]["dietary_preference"] == "vegan"

    meal_plan_week = []
    for idx, day_name in enumerate(days_names):
        p_dish = "High-Protein Soya Bhurji with Multigrain Toast" if is_vegan else "Sprouted Moong & Paneer Cheela"
        l_dish = "Tofu Curry with Brown Rice & Steamed Beans" if is_vegan else "Methi Phulka with Rajma & Cucumber Salad"
        d_dish = "Mixed Lentil Stew with Jowar Roti" if is_vegan else "Paneer & Palak Dal Khichdi with Curd"

        meal_plan_week.append({
            "day": day_name,
            "breakfast": {
                "name": p_dish,
                "ingredients": ["sprouted moong", "tofu" if is_vegan else "paneer", "onion", "tomato", "green chili", "coriander"],
                "calories": round(cal * 0.25, 1),
                "protein_g": round(prot * 0.28, 1),
                "carbs_g": round(carb * 0.24, 1),
                "fat_g": round(fat * 0.22, 1),
                "fiber_g": 8.0,
                "preparation_time_minutes": 15,
                "difficulty": "easy",
                "estimated_cost_inr": 45.0,
                "recipe_steps": ["Sauté ingredients in 1 tsp cold-pressed oil.", "Cook evenly on medium flame.", "Garnish with fresh coriander."],
                "youtube_url": "https://www.youtube.com/results?search_query=moong+cheela+healthy+recipe",
            },
            "mid_morning_snack": {
                "name": "Roasted Makhana with Lemon Water",
                "ingredients": ["makhana (foxnuts)", "black salt", "roasted cumin", "lemon"],
                "calories": round(cal * 0.10, 1),
                "protein_g": round(prot * 0.08, 1),
                "carbs_g": round(carb * 0.12, 1),
                "fat_g": round(fat * 0.10, 1),
                "fiber_g": 3.5,
                "preparation_time_minutes": 5,
                "difficulty": "easy",
                "estimated_cost_inr": 25.0,
                "recipe_steps": ["Dry roast makhana with rock salt until crisp."],
                "youtube_url": "https://www.youtube.com/results?search_query=roasted+makhana+snack",
            },
            "lunch": {
                "name": l_dish,
                "ingredients": ["whole wheat atta", "kidney beans" if not is_vegan else "tofu", "cucumber", "tomato", "lemon", "mustard oil"],
                "calories": round(cal * 0.32, 1),
                "protein_g": round(prot * 0.34, 1),
                "carbs_g": round(carb * 0.32, 1),
                "fat_g": round(fat * 0.30, 1),
                "fiber_g": 12.5,
                "preparation_time_minutes": 25,
                "difficulty": "moderate",
                "estimated_cost_inr": 75.0,
                "recipe_steps": ["Eat fresh kachumber salad first.", "Simmer protein gravy with mild spices.", "Pair with hot phulkas."],
                "youtube_url": "https://www.youtube.com/results?search_query=healthy+rajma+phulka+recipe",
            },
            "evening_snack": {
                "name": "Sprouted Kala Chana Chaat with Green Tea",
                "ingredients": ["black chana sprouts", "tomato", "onion", "lemon juice", "chaat masala"],
                "calories": round(cal * 0.08, 1),
                "protein_g": round(prot * 0.10, 1),
                "carbs_g": round(carb * 0.10, 1),
                "fat_g": round(fat * 0.08, 1),
                "fiber_g": 5.0,
                "preparation_time_minutes": 5,
                "difficulty": "easy",
                "estimated_cost_inr": 20.0,
                "recipe_steps": ["Toss steamed sprouts with raw diced vegetables and lemon juice."],
                "youtube_url": "https://www.youtube.com/results?search_query=kala+chana+chaat+sprouts",
            },
            "dinner": {
                "name": d_dish,
                "ingredients": ["yellow moong dal", "palak", "brown rice", "jeera", "curd" if not is_vegan else "lemon"],
                "calories": round(cal * 0.25, 1),
                "protein_g": round(prot * 0.20, 1),
                "carbs_g": round(carb * 0.22, 1),
                "fat_g": round(fat * 0.30, 1),
                "fiber_g": 9.0,
                "preparation_time_minutes": 20,
                "difficulty": "easy",
                "estimated_cost_inr": 60.0,
                "recipe_steps": ["Pressure cook dal and spinach together.", "Finish with light cumin tadka.", "Serve hot."],
                "youtube_url": "https://www.youtube.com/results?search_query=palak+khichdi+healthy",
            },
            "daily_totals": {
                "calories": cal,
                "protein_g": prot,
                "carbs_g": carb,
                "fat_g": fat,
                "fiber_g": 38.0,
                "water_ml": 2800.0,
            },
        })

    # 3. Store full profile
    profile_payload = {
        "health_profile": persona["health_profile"],
        "preference_profile": persona["preference_profile"],
        "daily_targets": daily_targets,
        "meal_plan": {"week": meal_plan_week},
        "grocery_list": {
            "Moong dal": "1 kg",
            "Atta (Whole wheat)": "5 kg",
            "Brown rice": "2 kg",
            "Spinach (Palak)": "1 kg",
            "Paneer / Tofu": "1.5 kg",
            "Cucumbers": "2 kg",
            "Tomatoes": "2 kg",
            "Roasted Makhana": "250 g",
        },
    }
    storage.upsert_profile(active_user_id, profile_payload)

    # 4. Seed 14 Days of Adherence Logs
    today = date.today()
    for i in range(13, -1, -1):
        log_date = (today - timedelta(days=i)).isoformat()
        # High adherence on most days, 1 partial, 1 skipped for realism
        if i == 5:
            status = "partial"
            logged_cal = round(cal * 0.65)
            logged_prot = round(prot * 0.6)
        elif i == 9:
            status = "skipped"
            logged_cal = 0
            logged_prot = 0
        else:
            status = "completed"
            logged_cal = round(cal * (0.94 + (i % 5) * 0.02))
            logged_prot = round(prot * (0.95 + (i % 4) * 0.02))

        storage.append("adherence_logs", {
            "user_id": active_user_id,
            "date": log_date,
            "meal_type": "lunch",
            "meal_name": meal_plan_week[i % 7]["lunch"]["name"],
            "status": status,
            "calories": logged_cal,
            "protein_g": logged_prot,
            "carbs_g": round(carb * 0.95),
            "fat_g": round(fat * 0.95),
            "water_ml": 2600.0 if status == "completed" else 1500.0,
            "sleep_hours": 7.5 if status == "completed" else 5.8,
            "mood": "great" if i < 4 else "good",
            "digestion": "comfortable",
            "notes": "Felt energized throughout the afternoon!" if status == "completed" else "Busy work meetings.",
        })

    # 5. Seed Coach Conversation History
    storage.append("chat_messages", {
        "user_id": active_user_id,
        "role": "user",
        "content": f"Hi Coach, I was just diagnosed with {persona['health_profile']['diseases'][0]}. How should I start?",
    })
    storage.append("chat_messages", {
        "user_id": active_user_id,
        "role": "assistant",
        "content": (
            f"Hello {persona['name']}! Don't worry, {persona['health_profile']['diseases'][0]} is highly responsive to nutritional calibration. "
            f"We have calibrated your daily energy to {round(cal)} kcal with {round(prot)}g of protein and 35g+ of daily dietary fiber. "
            f"The golden rule is food sequencing: always start your meals with raw salad or sautéed vegetables before your roti or rice. "
            f"This blunts your blood sugar peak by up to 35%!"
        ),
    })

    return {
        "activated": True,
        "persona_id": persona["id"],
        "user_id": active_user_id,
        "name": persona["name"],
        "summary": persona["tagline"],
        "daily_targets": daily_targets,
        "biomarkers": persona["biomarkers"],
        "days_seeded": 14,
    }
