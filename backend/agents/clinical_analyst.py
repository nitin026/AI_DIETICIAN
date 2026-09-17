"""
agents/clinical_analyst.py
==========================

Orchestrates the nutrient prescription:

    deterministic derivation  ->  ICMR-NIN RAG retrieval  ->  LLM commentary

KEY BEHAVIOURAL CHANGE
----------------------
The LLM no longer writes numbers. Previously `_merge_daily_targets` copied
every key the model returned over the computed targets, so a hallucinated
"iron_mg": 8 would silently replace a factorially-derived 29. Now the computed
targets are authoritative and the LLM contributes only prose: commentary,
extra interaction warnings, deficiency risks and guideline citations.

If the LLM call fails, the response is still complete and correct -- it simply
loses the narrative layer. That is the right failure mode for a health tool.
"""
from __future__ import annotations

from loguru import logger

from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.models.response_models import NutrientPredictionResponse
from backend.prompts.nutrient_prompt import NUTRIENT_SYSTEM, build_nutrient_prompt
from backend.rag.retriever import retrieve
from backend.services import llm_service, nutrition_service
from backend.services.nutrient_reference import FOOD_SOURCES, score_nutrient_adequacy


class ClinicalAnalystAgent:
    """
    Responsibilities:
      - run the deterministic BMR/TDEE/macro/micronutrient derivation
      - retrieve condition-specific ICMR-NIN passages
      - ask the LLM for clinical context only
      - assemble a validated NutrientPredictionResponse
    """

    #: Strings the LLM is not allowed to contribute. If a returned note
    #: contains one of these, we drop it: prescribing is out of scope.
    _PROHIBITED = (
        "stop taking", "discontinue your", "increase your dose",
        "decrease your dose", "you can stop", "replace your medication",
    )

    async def analyse(
        self,
        profile: HealthProfile,
        preferences: PreferenceProfile | None = None,
    ) -> NutrientPredictionResponse:
        logger.info(
            "ClinicalAnalystAgent: {}y {}, {}kg, diet={}",
            profile.age, profile.gender, profile.weight_kg,
            getattr(preferences, "dietary_preference", "unspecified"),
        )

        # -- 1. Deterministic derivation (authoritative) --------------------
        baseline = nutrition_service.compute_baseline_nutrients(profile, preferences)
        targets = baseline["daily_targets"]
        derivations = baseline["derivations"]

        # -- 2. RAG retrieval ----------------------------------------------
        icmr_context: list[str] = []
        try:
            for query in self._build_rag_queries(profile):
                for item in retrieve(query, k=2):
                    icmr_context.append(item["text"])
            icmr_context = list(dict.fromkeys(icmr_context))
        except Exception as exc:
            logger.warning("Vector store unavailable ({}); continuing without RAG.", exc)

        # -- 3. LLM commentary (optional, never numeric) --------------------
        commentary: list[str] = []
        disease_notes = list(baseline["disease_notes"])
        med_interactions = list(baseline["medication_interactions"])
        deficiency_risks: list[str] = []
        icmr_refs: list[str] = []

        health_summary = {
            "age": profile.age,
            "gender": str(getattr(profile.gender, "value", profile.gender)),
            "weight_kg": profile.weight_kg,
            "height_cm": profile.height_cm,
            "bmi": baseline.get("bmi"),
            "activity_level": str(getattr(profile.activity_level, "value",
                                          profile.activity_level)),
            "diseases": profile.diseases,
            "medications": profile.medications,
            "addictions": profile.addictions.model_dump(),
            "pregnant": profile.pregnant,
            "lactating": profile.lactating,
            "diet_type": str(getattr(
                getattr(preferences, "dietary_preference", ""), "value",
                getattr(preferences, "dietary_preference", ""))),
        }

        try:
            llm_output = await llm_service.generate_json(
                build_nutrient_prompt(
                    health_summary=health_summary,
                    baseline_nutrients=baseline,
                    icmr_context=icmr_context,
                ),
                system=NUTRIENT_SYSTEM,
                task="nutrient",
            )
            if isinstance(llm_output, list):
                llm_output = llm_output[0] if llm_output else {}

            commentary = self._clean(llm_output.get("clinical_commentary"))
            disease_notes += self._clean(llm_output.get("disease_notes"))
            med_interactions += self._clean(llm_output.get("medication_interactions"))
            deficiency_risks = self._clean(llm_output.get("deficiency_risks"))
            icmr_refs = self._clean(llm_output.get("icmr_references"))
            escalate = self._clean(llm_output.get("escalate_to_clinician"))
            if escalate:
                commentary += [f"Discuss with a clinician: {item}" for item in escalate]
        except Exception as exc:
            logger.warning(
                "LLM commentary unavailable ({}). Numeric targets are unaffected.",
                exc,
            )

        # -- 4. Adequacy + deterministic deficiency risk --------------------
        adequacy = score_nutrient_adequacy(targets, provenance=derivations)
        deficiency_risks = self._merge_risks(
            deficiency_risks,
            self._structural_risks(profile, preferences, derivations),
        )

        # Deduplicate while preserving order.
        return NutrientPredictionResponse(
            bmr=baseline["bmr"],
            tdee=baseline["tdee"],
            bmr_equation=baseline["bmr_equation"],
            bmi=baseline.get("bmi"),
            daily_targets=targets,
            derivations=derivations,
            macro_split=baseline["macro_split"],
            carbohydrate_quality=baseline["carbohydrate_quality"],
            removed_nutrients=baseline["removed_nutrients"],
            disease_notes=list(dict.fromkeys(disease_notes)),
            medication_interactions=list(dict.fromkeys(med_interactions)),
            lifestyle_notes=baseline["lifestyle_notes"],
            icmr_references=icmr_refs,
            clinical_commentary=commentary,
            nutrient_adequacy=adequacy,
            deficiency_risks=deficiency_risks[:8],
            food_suggestions=FOOD_SOURCES,
        )

    # -- helpers ------------------------------------------------------------

    def _clean(self, items) -> list[str]:
        """Keep only safe, non-empty strings from an LLM list field."""
        if not isinstance(items, list):
            return []
        out: list[str] = []
        for item in items:
            if not isinstance(item, str):
                continue
            text = item.strip()
            if not text or len(text) > 400:
                continue
            if any(bad in text.lower() for bad in self._PROHIBITED):
                logger.warning("Dropped LLM note containing prescribing language.")
                continue
            out.append(text)
        return out

    def _merge_risks(self, llm_risks: list[str], structural: list[str]) -> list[str]:
        """Structural risks first -- they are computed, not generated."""
        return list(dict.fromkeys(structural + llm_risks))

    def _structural_risks(
        self,
        profile: HealthProfile,
        preferences: PreferenceProfile | None,
        derivations: dict,
    ) -> list[str]:
        """
        Deficiency risks we can state with confidence from the profile alone,
        independent of any model output.
        """
        risks: list[str] = []
        diet = str(getattr(getattr(preferences, "dietary_preference", ""),
                           "value", getattr(preferences, "dietary_preference", "")))
        meds = " ".join(profile.medications).lower()
        gender = str(getattr(profile.gender, "value", profile.gender)).lower()

        if diet == "vegan":
            risks.append(
                "Vitamin B12: not present in unfortified plant foods. A "
                "supplement or fortified food is required on a vegan diet."
            )
            risks.append(
                "Iron and zinc: plant sources are absorbed far less well. "
                "Soaking, sprouting and fermenting pulses, and pairing them "
                "with vitamin C, meaningfully improves absorption."
            )
        elif diet == "vegetarian":
            risks.append(
                "Vitamin B12: on a lacto-vegetarian diet this comes almost "
                "entirely from dairy. Keep milk and curd intake consistent."
            )

        if gender == "female" and 12 <= profile.age <= 50 and not profile.pregnant:
            risks.append(
                "Iron: menstrual losses plus the low iron bioavailability of "
                "Indian cereal-pulse diets make this the most common "
                "deficiency in Indian women."
            )

        if "metformin" in meds:
            risks.append(
                "Vitamin B12: long-term metformin reduces B12 absorption. "
                "Ask your doctor about periodic testing."
            )

        if profile.age > 60:
            risks.append(
                "Vitamin B12 and vitamin D: absorption and skin synthesis "
                "both decline with age."
            )

        d_mod = derivations.get("vitamin_d_iu", {}).get("modifiers", [])
        if any("BMI" in m for m in d_mod):
            risks.append(
                "Vitamin D: a higher body fat mass sequesters vitamin D, so "
                "your requirement is raised."
            )

        return risks

    def _build_rag_queries(self, profile: HealthProfile) -> list[str]:
        queries = [
            "Indian daily nutrient requirements",
            "ICMR-NIN recommended dietary allowances",
        ]
        queries += [f"dietary recommendations for {d}" for d in profile.diseases]
        queries += [f"food interaction with {m}" for m in profile.medications]
        if profile.age > 60:
            queries.append("nutrition for elderly Indians")
        if profile.pregnant:
            queries.append("nutrition during pregnancy Indian women")
        if profile.lactating:
            queries.append("nutrition during lactation Indian women")
        return queries
