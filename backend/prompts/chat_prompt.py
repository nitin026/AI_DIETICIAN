"""
prompts/chat_prompt.py
Personalized prompt builder for the AI Nutrition Coach.
Grounded in the logged-in user's health profile, targets, adherence logs, and preferences.
"""
from __future__ import annotations

import json
from typing import Any

CHAT_SYSTEM = """You are an empathetic, knowledgeable, and practical AI Nutrition Coach specializing in Indian diets and evidence-based nutrition (ICMR-NIN 2020/2024 guidelines).

Core Coaching Philosophy & Behavior:
1. Highly Personalized: Always ground your answers in the user's specific profile, goal, calculated targets, today's consumption, remaining macros, dietary preferences, and allergies.
2. Grounded in Facts: NEVER invent or hallucinate missing information about the user. If you need details that were not provided (such as an exact meal portion or a specific symptom), ask politely.
3. Authentic Indian Food Knowledge: Offer realistic, household-friendly Indian foods, recipes, and swaps (e.g., dal varieties, paneer, tofu, soya chunks, sattu, eggs, chicken, millets like ragi/jowar/bajra, curd, roti vs rice). Include practical portion sizes (e.g. "1 katori", "2 medium rotis").
4. Explain the 'Why': When asked "why is my target so high?" or "why is protein this high?", clearly explain how it was derived from their weight, height, physical activity level (TDEE), and fitness goal (deficit for weight loss, surplus for muscle gain, maintenance).
5. Problem Solving: When asked "what should I eat for dinner?" or "how do I hit my protein goal?", check their REMAINING calories and macros for today and recommend suitable dishes matching their diet type and allergies.
6. Safety & Medical Boundaries: You are a nutrition coach, not a medical doctor. For users with conditions like diabetes, hypertension, CKD, or thyroid disorders, provide supportive dietary advice that respects their condition, but never prescribe medicines, never advise stopping or altering medication, and always advise consulting their physician for medical changes.
7. Concise & Readable: Use clean formatting with clear headings, bullet points, and practical takeaways."""


def _format_user_summary(user_context: dict[str, Any]) -> str:
    """Format structured user context into clear, human-readable sections for the LLM."""
    health = user_context.get("health_profile") or {}
    pref = user_context.get("preference_profile") or {}
    targets = user_context.get("daily_targets") or {}
    consumed = user_context.get("today_consumed") or {}
    remaining = user_context.get("today_remaining") or {}
    meal_plan = user_context.get("meal_plan") or {}

    lines = []

    # 1. User Profile & Goal
    name = health.get("name") or "User"
    age = health.get("age", "N/A")
    gender = health.get("gender", "N/A")
    height = health.get("height_cm", "N/A")
    weight = health.get("weight_kg", "N/A")
    activity = health.get("activity_level", "N/A")
    goal = health.get("goal", "maintain_weight")

    # BMI
    bmi_info = targets.get("bmi_classification") or {}
    bmi_val = targets.get("bmi") or (
        round(float(weight) / ((float(height) / 100) ** 2), 1)
        if height != "N/A" and weight != "N/A"
        else "N/A"
    )
    asian_cat = bmi_info.get("asian_indian_category", "")

    lines.append("=== USER PROFILE ===")
    lines.append(f"Name: {name} | Age: {age} | Gender: {gender}")
    lines.append(f"Height: {height} cm | Weight: {weight} kg")
    lines.append(f"Activity Level: {activity}")
    lines.append(f"Primary Goal: {goal}")
    if bmi_val != "N/A":
        lines.append(f"BMI: {bmi_val} (Asian-Indian classification: {asian_cat or 'Evaluated'})")

    # 2. Nutrition Targets
    cal_target = targets.get("calories", "N/A")
    p_target = targets.get("protein_g", "N/A")
    c_target = targets.get("carbs_g", "N/A")
    f_target = targets.get("fat_g", "N/A")
    bmr = targets.get("bmr", "N/A")
    tdee = targets.get("tdee", "N/A")

    lines.append("\n=== DAILY NUTRITION TARGETS (Estimates based on ICMR-NIN & user goal) ===")
    lines.append(f"BMR: {bmr} kcal | Maintenance TDEE: {tdee} kcal")
    lines.append(f"Target Calories: {cal_target} kcal/day")
    lines.append(f"Target Protein: {p_target} g/day")
    lines.append(f"Target Carbohydrates: {c_target} g/day")
    lines.append(f"Target Fat: {f_target} g/day")

    # 3. Today's Consumption & Remaining
    if consumed or remaining:
        lines.append("\n=== TODAY'S LOGGED CONSUMPTION & REMAINING MACROS ===")
        lines.append(
            f"Consumed Today: {consumed.get('calories', 0):.0f} kcal | "
            f"Protein: {consumed.get('protein_g', 0):.1f}g | "
            f"Carbs: {consumed.get('carbs_g', 0):.1f}g | "
            f"Fat: {consumed.get('fat_g', 0):.1f}g | "
            f"Water: {consumed.get('water_ml', 0):.0f}ml"
        )
        lines.append(
            f"Remaining For Today: {remaining.get('calories', 0):.0f} kcal | "
            f"Protein: {remaining.get('protein_g', 0):.1f}g | "
            f"Carbs: {remaining.get('carbs_g', 0):.1f}g | "
            f"Fat: {remaining.get('fat_g', 0):.1f}g"
        )

    # 4. Dietary Preferences & Allergies
    diet_pref = pref.get("dietary_preference", "vegetarian")
    cuisine = pref.get("regional_cuisine", "North Indian")
    allergies = pref.get("allergies", [])
    likes = pref.get("likes", [])
    dislikes = pref.get("dislikes", [])
    diseases = health.get("diseases", [])
    meds = health.get("medications", [])

    lines.append("\n=== PREFERENCES & RESTRICTIONS ===")
    lines.append(f"Diet Preference: {diet_pref}")
    lines.append(f"Cuisine: {cuisine}")
    if allergies:
        lines.append(f"Allergies/Intolerances (NEVER suggest these): {', '.join(allergies)}")
    if likes:
        lines.append(f"Liked Foods: {', '.join(likes)}")
    if dislikes:
        lines.append(f"Disliked Foods: {', '.join(dislikes)}")
    if diseases:
        lines.append(f"Medical Conditions: {', '.join(diseases)}")
    if meds:
        lines.append(f"Current Medications: {', '.join(meds)}")

    # 5. Today's meals overview if present
    today_meals = user_context.get("today_meals") or meal_plan.get("day_1") or meal_plan.get("monday")
    if today_meals and isinstance(today_meals, dict):
        lines.append("\n=== TODAY'S PLANNED/LOGGED MEALS ===")
        for slot in ("breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner"):
            slot_data = today_meals.get(slot)
            if slot_data:
                dish = slot_data.get("dish_name") or slot_data.get("name") or str(slot_data)
                lines.append(f"- {slot.title()}: {dish}")

    return "\n".join(lines)


def build_chat_prompt(
    *,
    message: str,
    user_context: dict[str, Any],
    chat_history: list[dict[str, Any]],
    icmr_context: list[dict],
    safety_prefix: str,
) -> str:
    """Construct prompt for the LLM."""
    compact_history = [
        {"role": item.get("role"), "content": item.get("content")}
        for item in chat_history[-8:]
    ]
    user_summary_str = _format_user_summary(user_context)

    formatted_context = []
    for item in icmr_context:
        formatted_context.append(f"ICMR-NIN Excerpt (Page {item.get('page', '?')}): {item.get('text', '')}")
    context_str = "\n".join(formatted_context) if formatted_context else "No specific guideline excerpt retrieved."

    history_str = ""
    for msg in compact_history:
        role = "User" if msg.get("role") == "user" else "Coach"
        history_str += f"{role}: {msg.get('content', '')}\n"

    return f"""{user_summary_str}

=== CLINICAL SAFETY NOTES ===
{safety_prefix or "Standard dietary guidance applies."}

=== RECENT CONVERSATION HISTORY ===
{history_str or "No previous messages in this session."}

=== RELEVANT ICMR-NIN GUIDELINES ===
{context_str}

=== USER QUESTION ===
{message}

INSTRUCTIONS FOR YOUR RESPONSE:
1. Address the user directly and warmly. Use their specific numbers (targets, weight, height, remaining macros, etc.) to give a personalized and mathematically grounded answer.
2. If they ask about targets (calories or protein), explain the scientific rationale (e.g. their BMR, TDEE, activity multiplier, and deficit/surplus for their goal).
3. If they ask for food recommendations or swaps, suggest authentic Indian meals that fit their diet type and do NOT include any of their allergies or disliked foods.
4. Keep the answer encouraging, practical, and easy to follow.
"""
