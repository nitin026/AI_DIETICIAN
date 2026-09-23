"""routers/nutrients_router.py"""
from fastapi import APIRouter, Depends

from backend.deps import current_user_id

from backend.agents.clinical_analyst import ClinicalAnalystAgent
from backend.models.request_models import NutrientPredictionRequest
from backend.models.response_models import NutrientPredictionResponse

router = APIRouter(dependencies=[Depends(current_user_id)])
agent = ClinicalAnalystAgent()


@router.post("", response_model=NutrientPredictionResponse)
async def predict_nutrients(
    request: NutrientPredictionRequest,
) -> NutrientPredictionResponse:
    """
    Personalised daily nutrient targets.

    Every micronutrient is derived from the person's own specifications
    (body weight, energy requirement, protein intake, sex, age, life stage and
    diet type) using published methods, and each value is returned with its
    formula and citation in `derivations`. Nutrients with no published
    derivation method are omitted and listed in `removed_nutrients` with the
    reason.

    Pipeline: BMR -> TDEE -> disease-adjusted energy and macros ->
    micronutrient derivation -> ICMR-NIN retrieval -> LLM clinical commentary.
    The LLM cannot alter any numeric target.
    """
    return await agent.analyse(request.health_profile, request.preference_profile)
