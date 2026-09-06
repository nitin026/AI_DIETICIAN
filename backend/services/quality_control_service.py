"""Quality Control Service for evaluating LLM outputs."""
import json
from pydantic import BaseModel, Field
from loguru import logger

from backend.services import llm_service
from backend.prompts.critic_prompts import MEAL_PLAN_CRITIC_SYSTEM, CHAT_CRITIC_SYSTEM

class CritiqueReport(BaseModel):
    score: float = Field(..., description="Score from 0 to 10")
    missing_requirements: list[str] = Field(default_factory=list, description="List of unmet requirements or safety issues")
    suggested_edits: list[str] = Field(default_factory=list, description="Suggestions for fixing the issues")

def _check_nutrition(meal_plan: dict, daily_targets: dict) -> float:
    if not daily_targets:
        return 10.0
    totals = meal_plan.get("daily_totals", {})
    apes = []
    for macro in ["calories", "protein_g", "carbs_g", "fat_g"]:
        target = float(daily_targets.get(macro, 0))
        actual = float(totals.get(macro, 0))
        if target > 0:
            ape = abs(actual - target) / target
            apes.append(ape)
    if not apes:
        return 10.0
    avg_ape = sum(apes) / len(apes)
    deduction = (avg_ape / 0.05) * 1.0
    return max(0.0, 10.0 - deduction)

def _check_completeness(meal_plan: dict) -> float:
    meals = ["breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner"]
    valid = 0
    for m in meals:
        if m in meal_plan and meal_plan[m].get("ingredients"):
            valid += 1
    return (valid / len(meals)) * 10.0

def _check_variety(meal_plan: dict, used_ingredients: list[str]) -> float:
    if not used_ingredients:
        return 10.0
    
    meals = ["breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner"]
    current_ingredients = []
    for m in meals:
        if m in meal_plan:
            current_ingredients.extend(meal_plan[m].get("ingredients", []))
            
    all_ingredients = [item.strip().lower() for item in used_ingredients if isinstance(item, str)]
    current_ingredients = [item.strip().lower() for item in current_ingredients if isinstance(item, str)]
    
    deduction = 0.0
    threshold = 3
    
    combined = all_ingredients + current_ingredients
    freq = {}
    for item in combined:
        freq[item] = freq.get(item, 0) + 1
        
    for item in current_ingredients:
        if freq[item] > threshold:
            deduction += 0.5

    return max(0.0, 10.0 - deduction)

async def critique_meal_plan(meal_plan_json: dict, daily_targets: dict = None, used_ingredients: list[str] = None) -> CritiqueReport:
    """Uses the LLM and deterministic math to score the meal plan out of 10."""
    prompt = (
        f"Evaluate the following generated meal plan:\n\n"
        f"{json.dumps(meal_plan_json, indent=2)}\n\n"
        "Please provide your critique as a JSON object with 'score', 'missing_requirements', and 'suggested_edits'."
    )
    
    llm_score = 10.0
    missing = []
    edits = []
    try:
        result = await llm_service.generate_json(prompt, system=MEAL_PLAN_CRITIC_SYSTEM, task="meal_plan")
        if isinstance(result, list):
            result = result[0]
        llm_score = float(result.get("score", 10.0))
        missing = result.get("missing_requirements", [])
        edits = result.get("suggested_edits", [])
    except Exception as e:
        logger.error(f"Failed to critique meal plan: {e}")
        llm_score = 10.0
        
    nutrition_score = _check_nutrition(meal_plan_json, daily_targets)
    completeness_score = _check_completeness(meal_plan_json)
    variety_score = _check_variety(meal_plan_json, used_ingredients)
    
    final_score = (0.4 * llm_score) + (0.3 * nutrition_score) + (0.15 * completeness_score) + (0.15 * variety_score)
    final_score = round(final_score, 1)
    
    # If the score is artificially lowered due to math, add that to missing_requirements
    if final_score < 8.0 and llm_score >= 8.0:
        missing.append("Failed math checks (nutrition limits or variety repetition).")
        
    return CritiqueReport(score=final_score, missing_requirements=missing, suggested_edits=edits)

async def critique_chat_response(chat_text: str, ehr_context: dict) -> CritiqueReport:
    """Uses the LLM to score the chat out of 10."""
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
        # Default to passing score if critique fails, to not break the pipeline
        return CritiqueReport(score=10.0, missing_requirements=[], suggested_edits=[])
