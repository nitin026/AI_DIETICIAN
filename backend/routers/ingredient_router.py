"""routers/ingredient_router.py"""
from fastapi import APIRouter, Depends

from backend.deps import current_user_id
from backend.agents.ingredient_validator import IngredientValidatorAgent
from backend.models.request_models import IngredientValidationRequest
from backend.models.response_models import IngredientValidationResponse

router = APIRouter(dependencies=[Depends(current_user_id)])
agent = IngredientValidatorAgent()


@router.post("", response_model=IngredientValidationResponse)
async def validate_ingredients(
    request: IngredientValidationRequest,
    user_id: str = Depends(current_user_id),
) -> IngredientValidationResponse:
    """
    Validate meal plan ingredients against the pantry.
    Returns a revised meal plan with substitutions and a grocery alert list.
    Substitutes are screened against the caller's saved allergies, diet and conditions.
    """
    from backend.services.nutrition_service import targets_for_saved_profile
    from backend.services.storage_service import storage
    from backend.services.user_exclusions import exclusions_for_user

    return await agent.validate(
        meal_plan=request.meal_plan,
        pantry=request.pantry_ingredients,
        nutrient_targets=targets_for_saved_profile(storage.get_profile(user_id)) or {},
        exclusions=exclusions_for_user(user_id),
    )
