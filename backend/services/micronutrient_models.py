"""
services/micronutrient_models.py
================================

Physiologically-derived micronutrient targets.

WHY THIS FILE EXISTS
--------------------
The previous implementation held a flat dict of ~33 constants
(`BASE_MICRONUTRIENT_TARGETS`) and returned the same number to every user
regardless of body weight, energy requirement, sex or diet. Those were
fallback numbers, not personalised targets.

This module replaces that with an explicit derivation engine. Every nutrient
that survives here has a published method that maps *person specifications*
(body weight, energy requirement, protein intake, PUFA intake, sex, age,
life stage, diet type) onto a requirement. Every number carries its method
and its citation.

DESIGN: ANCHOR + MECHANISM
--------------------------
For each nutrient we:

  1. Anchor on the official ICMR-NIN 2020 RDA for the *reference Indian adult*
     of that sex (man 65 kg / 2710 kcal moderate; woman 55 kg / 2130 kcal
     moderate).
  2. Scale that anchor by the mechanism the expert committee itself documented
     (per 1000 kcal, per kg body weight, per g protein, per g PUFA, or a
     factorial loss/bioavailability model).
  3. Apply life-stage, disease, medication and lifestyle modifiers.

This guarantees that a reference Indian adult receives exactly the published
ICMR-NIN 2020 RDA, while everybody else is scaled by the committee's own
documented relationship instead of receiving the reference value verbatim.

Two independent checks that the anchor+mechanism approach recovers the real
committee arithmetic:

  * Vitamin A: ICMR RDA is 1000 ug/d (man, 65 kg) and 840 ug/d (woman, 55 kg).
    1000/65 = 15.38 ug/kg, 840/55 = 15.27 ug/kg -- the published values are
    body-weight proportional to within 0.7%.
  * Niacin: ICMR RDA is 18 mg (man, 2710 kcal) and 14 mg (woman, 2130 kcal).
    18/2710 = 6.64 mg/1000 kcal, 14/2130 = 6.57 mg/1000 kcal -- recovering the
    FAO/WHO figure of 6.6 mg NE/1000 kcal to two significant figures.

NUTRIENTS DELIBERATELY REMOVED
------------------------------
The following were dropped because no published method derives them from a
person's specifications. The IOM states that EARs "have not been established"
for these and that the Adequate Intake was set from *median observed intake of
a healthy population* -- which is a fallback number by construction, so
personalising it would be fabrication:

  chromium      IOM 2001: insufficient evidence for an EAR; AI from mean intakes
  manganese     IOM 2001: insufficient data for an EAR; AI from FDA Total Diet
                Study median intakes
  molybdenum    balance studies at fixed intakes only; no person-level model,
                and dietary deficiency is essentially unknown in humans
  biotin (B7)   IOM 1998: AI only, no EAR, no scaling relationship
  pantothenic   IOM 1998: AI set to replace urinary excretion; a single flat
    acid (B5)   5 mg/d with no personalisation mechanism
  glycemic      not a nutrient requirement at all -- GI is a property of a food,
    index/load  not a quantity a person requires. Retained instead as
                carbohydrate-quality *guidance* (see CARB_QUALITY_GUIDANCE),
                which is what it actually is.

PRIMARY SOURCES
---------------
[ICMR2020]  ICMR-NIN Expert Group. Nutrient Requirements for Indians:
            Recommended Dietary Allowances (RDA) and Estimated Average
            Requirements (EAR). ICMR-National Institute of Nutrition,
            Hyderabad, 2020. https://www.nin.res.in/rdabook/brief_note.pdf
[FAOWHO2004] FAO/WHO. Vitamin and Mineral Requirements in Human Nutrition,
            2nd ed. Geneva: WHO, 2004.
[IOM1998]   Institute of Medicine. DRIs for Thiamin, Riboflavin, Niacin,
            Vitamin B6, Folate, Vitamin B12, Pantothenic Acid, Biotin and
            Choline. Washington DC: National Academies Press, 1998.
[IOM2000]   Institute of Medicine. DRIs for Vitamin C, Vitamin E, Selenium and
            Carotenoids. Washington DC: National Academies Press, 2000.
[IOM2001]   Institute of Medicine. DRIs for Vitamin A, Vitamin K, ... Iron,
            Manganese, Molybdenum, ... and Zinc. Washington DC: NAP, 2001.
[IOM2005]   Institute of Medicine. DRIs for Water, Potassium, Sodium, Chloride
            and Sulfate. Washington DC: National Academies Press, 2005.
[EFSA2014]  EFSA NDA Panel. Scientific Opinion on Dietary Reference Values for
            zinc. EFSA Journal 2014;12(10):3844.
[EFSA2019]  EFSA NDA Panel. Dietary reference values for chloride.
            EFSA Journal 2019;17(9):5779.
[IZiNCG2004] Hotz C, Brown KH (eds). IZiNCG Technical Document #1. Assessment
            of the risk of zinc deficiency in populations. Food Nutr Bull
            2004;25(1 Suppl 2):S91-204.
[Gibson2016] Gibson RS, King JC, Lowe N. A review of dietary zinc
            recommendations. Food Nutr Bull 2016;37(4):443-460.
[Horwitt1974] Horwitt MK. Vitamin E: a re-examination. Am J Clin Nutr
            1974;27(10):1182-1193. (vitamin E : PUFA ratio)
[Raederstorff2015] Raederstorff D, Wyss A, Calder PC, Weber P, Eggersdorfer M.
            Vitamin E function and requirements in relation to PUFA.
            Br J Nutr 2015;114(8):1113-1122.
[Hansen2001] Hansen CM, Leklem JE, Miller LT. Vitamin B-6 requirement and
            dietary protein. J Nutr (B6 per g protein: EAR 0.016 mg/g,
            RDA 0.018-0.020 mg/g)
[Bender1989] Bender DA. Vitamin B6 requirements and recommendations.
            Eur J Clin Nutr 1989;43(5):289-309. (15 ug B6 / g protein)
[WHO2012]   WHO. Guideline: Sodium intake for adults and children /
            Potassium intake for adults and children. Geneva: WHO, 2012.
            (sodium < 2000 mg/d; potassium >= 3510 mg/d -- adopted verbatim
            by [ICMR2020])
[Zeisel2005] Zeisel SH et al. Ad libitum choline intake in healthy individuals
            meets or exceeds the proposed adequate intake level. J Nutr 2005.
            (IOM choline AI of 550 mg M / 425 mg F both equal 7 mg/kg/d)
[Green1968] Green R, Charlton R, Seftel H, et al. Body iron excretion in man.
            Am J Med 1968;45:336-353. (basal iron loss 0.014 mg/kg/d)
[Harvey2018] Harvey LJ, Berti C, Casgrain A, et al. Approaches used to estimate
            bioavailability when deriving dietary reference values for iron and
            zinc in adults. Proc Nutr Soc 2018;77(4):373-382.

MEDICAL DISCLAIMER
------------------
These are population-level dietary reference values scaled to an individual's
anthropometry. They are educational estimates, not a clinical prescription, and
they do not replace assessment by a registered dietitian or physician.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Callable, Optional

from backend.services.conditions import (
    ANAEMIA, CELIAC, CIRRHOSIS, CKD, GLYCAEMIC, HAEMOCHROMATOSIS, HEART_FAILURE,
    HYPERTENSION, HYPERTHYROID, HYPOTHYROID, IBD, KIDNEY_STONES, MALABSORPTION,
    NAFLD, OSTEOPOROSIS, THAL_MAJOR, THAL_TRAIT, THAL_UNSPECIFIED,
    VITAMIN_D_DEFICIENCY, ConditionProfile, parse_conditions,
)


# =============================================================================
# Reference individuals -- ICMR-NIN 2020, Tables 1b / 2a / 3 / 4
# =============================================================================

#: Reference Indian adult, 20-39 y, normal BMI. [ICMR2020] section "Reference
#: Body Weights": "reference Indian adult man and woman are individuals between
#: the age of 20-39y and bodyweight of 65 kg and 55 kg respectively."
REFERENCE_WEIGHT_KG: dict[str, float] = {"male": 65.0, "female": 55.0}

#: Reference energy requirement at *moderate* physical activity, the level the
#: ICMR vitamin/mineral tables are indexed against. [ICMR2020] Table 1b.
REFERENCE_ENERGY_KCAL: dict[str, float] = {"male": 2710.0, "female": 2130.0}

#: BMI above which per-kg scaling switches from measured to adjusted weight.
OBESITY_BMI_THRESHOLD = 30.0
#: Obesity in Asian Indians (Misra et al., JAPI 2009;57:163; reaffirmed in the
#: 2025 revision). Used where the question is adiposity, not dosing weight.
ASIAN_INDIAN_OBESITY_BMI = 25.0
#: Reference BMI for ideal body weight -- the midpoint of the healthy range.
IDEAL_BMI = 22.5
#: Share of excess weight treated as metabolically active tissue. The standard
#: clinical dosing adjustment; roughly a third of weight gained above ideal is
#: lean mass, and 0.4 is the convention [ASPEN2016].
ADIPOSE_ACTIVE_FRACTION = 0.4


class Method(str, Enum):
    """How a target is derived from the person's specifications."""

    ENERGY_SCALED = "energy_scaled"        # per 1000 kcal of energy requirement
    WEIGHT_SCALED = "weight_scaled"        # per kg body weight
    PROTEIN_COUPLED = "protein_coupled"    # per g of dietary protein
    PUFA_COUPLED = "pufa_coupled"          # per g of dietary PUFA
    SODIUM_COUPLED = "sodium_coupled"      # equimolar to sodium
    CALCIUM_COUPLED = "calcium_coupled"    # fixed molar ratio to calcium
    FACTORIAL = "factorial"                # losses / bioavailability
    POPULATION_FIXED = "population_fixed"  # genuinely not person-scaled


@dataclass(frozen=True)
class Derivation:
    """A single computed target plus the full provenance behind it."""

    key: str
    label: str
    value: float
    unit: str
    method: Method
    formula: str
    inputs: dict[str, Any]
    citation: str
    rationale: str
    modifiers: list[str] = field(default_factory=list)

    #: The tolerable upper intake level for this nutrient, if one is published.
    upper_limit: Optional[float] = None
    #: "total" (the UL covers food + supplements, so the target is capped at it)
    #: or "supplemental" (the UL covers supplements and fortificants only, so it
    #: is reported as a supplementation warning and does not cap food intake).
    upper_limit_basis: Optional[str] = None
    upper_limit_citation: Optional[str] = None
    #: True when the derived requirement exceeded the UL and was cut down to it.
    capped_at_upper_limit: bool = False
    #: What the requirement model asked for before the cap.
    uncapped_value: Optional[float] = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "value": self.value,
            "unit": self.unit,
            "method": self.method.value,
            "formula": self.formula,
            "inputs": self.inputs,
            "citation": self.citation,
            "rationale": self.rationale,
            "modifiers": list(self.modifiers),
            "upper_limit": self.upper_limit,
            "upper_limit_basis": self.upper_limit_basis,
            "upper_limit_citation": self.upper_limit_citation,
            "capped_at_upper_limit": self.capped_at_upper_limit,
            "uncapped_value": self.uncapped_value,
        }


@dataclass
class PersonSpec:
    """
    Everything the derivation engine is allowed to depend on.

    Built once from the HealthProfile + PreferenceProfile + the already-computed
    energy and macro prescription, so that no nutrient model has to reach back
    into request models or recompute BMR.
    """

    age: int
    sex: str                     # "male" | "female" | "other"
    weight_kg: float
    height_cm: float
    energy_kcal: float           # TDEE after disease adjustment
    protein_g: float             # prescribed dietary protein
    fat_g: float
    diet_type: str = "vegetarian"   # vegetarian | eggetarian | non_vegetarian | vegan
    diseases: tuple[str, ...] = ()
    medications: tuple[str, ...] = ()
    smoking: str = "never"
    alcohol: str = "never"
    pregnant: bool = False
    lactating: bool = False
    #: Measured eGFR (mL/min/1.73m2), when known. Stages kidney disease.
    egfr: Optional[float] = None
    #: Serum potassium (mmol/L), when known. Drives potassium restriction.
    serum_potassium: Optional[float] = None
    #: Parsed from `diseases` in __post_init__ when not supplied. Free-text
    #: substring checks are what let "low bp" restrict salt; every rule now
    #: tests these canonical codes instead.
    conditions: Optional[ConditionProfile] = None

    # ---- derived helpers -------------------------------------------------

    @property
    def bmi(self) -> float:
        return self.weight_kg / ((self.height_cm / 100.0) ** 2)

    @property
    def ideal_weight_kg(self) -> float:
        """Weight at the midpoint of the healthy BMI range for this height."""
        return IDEAL_BMI * ((self.height_cm / 100.0) ** 2)

    @property
    def uses_adjusted_weight(self) -> bool:
        return self.bmi > OBESITY_BMI_THRESHOLD

    @property
    def scaling_weight_kg(self) -> float:
        """
        The body weight that per-kg nutrient scaling should use.

        Micronutrient requirements track metabolically active tissue. Adipose
        tissue is not inert, but neither is it proportionally demanding, so
        scaling strictly by the number on the scale over-prescribes at the
        extremes: a 200 kg adult came out of this engine at 3080 mcg RAE of
        vitamin A and 60.5 mg of iron -- both above the tolerable upper intake
        level -- purely because the requirement model multiplied by 200.

        Above BMI 30 this returns adjusted body weight, the convention used
        throughout clinical nutrition dosing: ideal weight plus 40% of the
        excess. Below it, measured weight is used unchanged, so nothing about
        the normal-weight case moves.
        """
        if not self.uses_adjusted_weight:
            return self.weight_kg
        ideal = self.ideal_weight_kg
        return ideal + ADIPOSE_ACTIVE_FRACTION * (self.weight_kg - ideal)

    def weight_scaling_note(self) -> list[str]:
        """The modifier to attach whenever the adjusted weight was used."""
        if not self.uses_adjusted_weight:
            return []
        return [
            f"scaled on adjusted body weight {self.scaling_weight_kg:.1f} kg "
            f"rather than measured {self.weight_kg:.1f} kg (BMI {self.bmi:.1f}): "
            f"nutrient requirements follow metabolically active tissue, not "
            f"adipose mass"
        ]

    @property
    def biological_reference_sex(self) -> str:
        """
        Reference tables exist only for 'male' and 'female'. For users who
        select 'other' we use the mean of the two reference sets rather than
        silently defaulting to male, and we say so in the rationale.
        """
        return self.sex if self.sex in ("male", "female") else "average"

    @property
    def reference_weight(self) -> float:
        if self.biological_reference_sex == "average":
            return (REFERENCE_WEIGHT_KG["male"] + REFERENCE_WEIGHT_KG["female"]) / 2
        return REFERENCE_WEIGHT_KG[self.biological_reference_sex]

    @property
    def reference_energy(self) -> float:
        if self.biological_reference_sex == "average":
            return (REFERENCE_ENERGY_KCAL["male"] + REFERENCE_ENERGY_KCAL["female"]) / 2
        return REFERENCE_ENERGY_KCAL[self.biological_reference_sex]

    @property
    def menstruating(self) -> bool:
        """
        Menstrual iron losses apply to females of reproductive age who are not
        pregnant. Boundaries follow the ICMR life-stage groups (menarche is
        modelled from the 10-12 y group; menopause at ~50 y).
        """
        return (
            self.biological_reference_sex == "female"
            and 12 <= self.age <= 50
            and not self.pregnant
        )

    def __post_init__(self) -> None:
        if self.conditions is None:
            self.conditions = parse_conditions(self.diseases, egfr=self.egfr)

    def has_condition(self, *codes: str) -> bool:
        """Test canonical condition codes (see services/conditions.py)."""
        return self.conditions.has(*codes)

    def on_medication(self, *needles: str) -> bool:
        blob = " ".join(self.medications).lower()
        return any(n in blob for n in needles)

    def by_sex(self, male: float, female: float) -> float:
        if self.biological_reference_sex == "male":
            return male
        if self.biological_reference_sex == "female":
            return female
        return (male + female) / 2


# =============================================================================
# ICMR-NIN 2020 anchors: the published RDA for the reference adult
# =============================================================================
# [ICMR2020] Tables 3 (males) and 4 (females). These are the *anchor* values;
# the engine below scales each one by the committee's documented mechanism.

ICMR_ANCHOR: dict[str, dict[str, float]] = {
    #                       male    female
    "vitamin_a_mcg":     {"male": 1000, "female": 840},
    "vitamin_b1_mg":     {"male": 1.8,  "female": 1.7},
    "vitamin_b2_mg":     {"male": 2.5,  "female": 2.4},
    "vitamin_b3_mg":     {"male": 18,   "female": 14},
    "vitamin_b6_mg":     {"male": 2.4,  "female": 1.9},
    "vitamin_b9_mcg":    {"male": 300,  "female": 220},
    "vitamin_b12_mcg":   {"male": 2.2,  "female": 2.2},
    "vitamin_c_mg":      {"male": 80,   "female": 65},
    "vitamin_d_iu":      {"male": 600,  "female": 600},
    "calcium_mg":        {"male": 1000, "female": 1000},
    "magnesium_mg":      {"male": 440,  "female": 370},
    "iron_mg":           {"male": 19,   "female": 29},
    "zinc_mg":           {"male": 17,   "female": 13},
    "iodine_mcg":        {"male": 150,  "female": 150},
    "selenium_mcg":      {"male": 40,   "female": 40},
}

#: ICMR-NIN 2020 EAR, used where the EAR:RDA relationship carries information
#: about the shape of the requirement distribution (notably iron, whose
#: distribution is right-skewed by menstrual losses). [ICMR2020] Tables 3 & 4.
ICMR_EAR: dict[str, dict[str, float]] = {
    "iron_mg": {"male": 11, "female": 15},
    "zinc_mg": {"male": 14, "female": 11},
}


# =============================================================================
# Coefficients derived from the anchors (documented, not invented)
# =============================================================================

def _per_1000kcal(nutrient: str, sex: str) -> float:
    """Back out the ICMR per-1000-kcal coefficient from the published RDA."""
    return ICMR_ANCHOR[nutrient][sex] / REFERENCE_ENERGY_KCAL[sex] * 1000.0


def _per_kg(nutrient: str, sex: str) -> float:
    """Back out the ICMR per-kg coefficient from the published RDA."""
    return ICMR_ANCHOR[nutrient][sex] / REFERENCE_WEIGHT_KG[sex]


# ---- Published coefficients we cross-check the anchors against --------------

#: [ICMR2020] "the committee recommends the requirements of thiamine
#: (men 0.6 mg/1000 kcal; women 0.8 mg/1000 kcal) and riboflavin
#: (men 0.9 mg/1000 kcal; women 1.1 mg/1000 kcal) based on ETK-AC (1.15) and
#: EGR-AC cut-off values (1.2)". Our back-calculated coefficients are
#: thiamin 0.66/0.80 and riboflavin 0.92/1.13 -- agreeing with the published
#: figures to within rounding of the RDA table.
PUBLISHED_THIAMIN_PER_1000KCAL = {"male": 0.6, "female": 0.8}
PUBLISHED_RIBOFLAVIN_PER_1000KCAL = {"male": 0.9, "female": 1.1}

#: [FAOWHO2004] ch.3: 5.6 mg NE/1000 kcal is minimally sufficient (EAR);
#: 6.6 mg NE/1000 kcal is the recommended intake. Back-calculating the ICMR
#: anchors gives 6.64 (M) and 6.57 (F) -- the same number.
NIACIN_MG_NE_PER_1000KCAL = 6.6
NIACIN_FLOOR_MG = 13.0   # [FAOWHO2004]: absolute minimum regardless of energy

#: [ICMR2020] "The amount of fiber is recommended based on energy intake.
#: Fiber intake of 30 g/2000 kcal is considered to be safe."
#: (The US DRI equivalent is 14 g/1000 kcal, [IOM2005].)
FIBER_G_PER_1000KCAL = 15.0

#: [ICMR2020] "the density of ascorbic acid in the daily diet should be at
#: least 20 mg/1000 kcal for improved iron absorption" -- a floor, not the
#: requirement. The requirement itself back-calculates to ~30 mg/1000 kcal.
VITAMIN_C_MIN_DENSITY_PER_1000KCAL = 20.0

#: [IOM2000]: smokers require an additional 35 mg/d of vitamin C because of
#: increased oxidative stress and accelerated metabolic turnover.
VITAMIN_C_SMOKER_ADDITION_MG = 35.0

#: [Green1968], adopted by [FAOWHO2004], [IOM2001] and [EFSA2014]:
#: basal (obligatory) iron loss is 0.014 mg/kg body weight/day.
IRON_BASAL_LOSS_MG_PER_KG = 0.014

#: Median and 97.5th-percentile menstrual iron loss, back-calculated from the
#: ICMR anchors: EAR 15 mg x 8% = 1.20 mg absorbed, minus 55 kg x 0.014 =
#: 0.77 mg basal, leaves 0.43 mg/d median. The RDA implies ~1.55 mg/d at the
#: upper percentile. Both agree with the menstrual-loss literature summarised
#: in [Harvey2018].
IRON_MENSTRUAL_MEDIAN_MG = 0.43
IRON_MENSTRUAL_P975_MG = 1.55

#: [ICMR2020]: "8% absorption for men, women and adolescents, and 6% for
#: children is considered by the present committee." The diet-type modifiers
#: below move around that 8% baseline using the heme/phytate reasoning in
#: [Harvey2018] and [FAOWHO2004] ch.13.
IRON_BIOAVAILABILITY = {
    "icmr_baseline": 0.08,
    "non_vegetarian": 0.10,   # heme iron fraction raises absorption
    "eggetarian": 0.085,
    "vegetarian": 0.08,       # the ICMR baseline: cereal-pulse Indian diet
    "vegan": 0.06,            # highest phytate, no heme, no dairy
}

#: Zinc absorption by diet type. [IZiNCG2004] / [Gibson2016] give fractional
#: absorption of ~26% (men) and ~34% (women) for mixed/refined diets
#: (phytate:zinc molar ratio ~11) versus ~18% and ~25% for unrefined
#: cereal-based diets (P:Z ~24). The ICMR anchor assumes the Indian
#: cereal-pulse pattern, so modifiers are expressed relative to that.
ZINC_DIET_MODIFIER = {
    "non_vegetarian": 0.85,   # animal protein improves absorption
    "eggetarian": 0.92,
    "vegetarian": 1.00,       # ICMR baseline
    "vegan": 1.25,            # highest phytate load
}

#: [Hansen2001] EAR 0.016 mg B6/g protein, RDA 0.018-0.020 mg/g.
#: [Bender1989] 15 ug/g as a population-adequate figure.
#: Cross-check: the ICMR anchor of 2.4 mg for a man eating ~115 g protein in a
#: 2710 kcal diet implies 0.021 mg/g -- consistent with the RDA-grade figure.
B6_MG_PER_G_PROTEIN = 0.020
#: NOTE: [IOM1998] and [EFSA2016] both decline to standardise B6 on protein,
#: judging the evidence for linearity weak. We therefore apply the coupling but
#: floor the result at the ICMR anchor so it can only ever raise the target for
#: high-protein diets, never lower it below the national recommendation.

#: [Horwitt1974], reaffirmed by [Raederstorff2015]: a basal requirement of
#: ~4 mg/d of alpha-tocopherol plus 0.4-0.6 mg per gram of dietary PUFA.
VITAMIN_E_BASAL_MG = 4.0
VITAMIN_E_MG_PER_G_PUFA = 0.5

#: [ICMR2020]: 6.6 g/d n-6 and 2.2 g/d n-3 for the reference adult, i.e. a 3:1
#: ratio. Expressed per 1000 kcal against the male reference energy.
OMEGA6_G_PER_1000KCAL = 6.6 / 2710.0 * 1000.0   # ~2.44 g
OMEGA3_G_PER_1000KCAL = 2.2 / 2710.0 * 1000.0   # ~0.81 g

#: [IOM2005] and [EFSA2019] both set chloride equimolar to sodium.
#: Molar masses: Na 22.990, Cl 35.453 -> factor 1.5421.
CHLORIDE_PER_SODIUM_MASS_RATIO = 35.453 / 22.990

#: [WHO2012], adopted verbatim by [ICMR2020].
SODIUM_LIMIT_MG = 2000.0
POTASSIUM_TARGET_MG = 3510.0

#: [Zeisel2005] / [IOM1998]: the choline AI of 550 mg (men) and 425 mg (women)
#: both correspond to 7 mg/kg body weight/day.
CHOLINE_MG_PER_KG = 7.0

#: US RDA (1989) basis for vitamin K, retained by several bodies as the only
#: body-size relationship available: 1 ug/kg body weight/day. [IOM2001] sets an
#: AI rather than an EAR, so this is an AI-grade estimate.
VITAMIN_K_MCG_PER_KG = 1.0
VITAMIN_K_FLOOR_MCG = 55.0

#: [ICMR2020] treats calcium and phosphorus together and recommends an
#: approximately 1:1 dietary Ca:P mass ratio for adults.
PHOSPHORUS_PER_CALCIUM_RATIO = 1.0

#: Water. [ICMR2020]/[IOM2005] express total water needs against energy
#: turnover (~1 ml/kcal) or body weight (30-35 ml/kg). We use the body-weight
#: form and cross-check against energy.
WATER_ML_PER_KG = 33.0

#: Fluid ceilings where restriction is standard of care, most specific first.
#: These are conventional starting allowances, not prescriptions: the real
#: number comes from residual urine output, dry weight and serum sodium.
#: Early CKD is not fluid-restricted (it was: any mention of "renal" got 1.5 L),
#: so the kidney rule requires stage 4-5.
FLUID_RESTRICTIONS: tuple[tuple[Any, float, str], ...] = (
    (lambda spec: spec.conditions.on_dialysis, 1000.0,
     "dialysis, where fluid between sessions accumulates"),
    (lambda spec: spec.has_condition(CIRRHOSIS), 1500.0,
     "cirrhosis with fluid retention"),
    (lambda spec: spec.conditions.advanced_ckd, 1500.0,
     "advanced chronic kidney disease (stage 4-5)"),
    (lambda spec: spec.has_condition(HEART_FAILURE), 2000.0,
     "heart failure"),
)

#: Sustained intake above this can outrun renal free-water clearance. Cases of
#: fatal dilutional hyponatraemia in healthy adults cluster well above it.
MAX_SAFE_WATER_ML = 4000.0


# =============================================================================
# Individual nutrient models
# =============================================================================
# Each builder returns a Derivation. They are pure functions of PersonSpec so
# they can be unit-tested and so the UI can explain any number on demand.


def _energy_scaled(
    spec: PersonSpec,
    key: str,
    label: str,
    unit: str,
    citation: str,
    rationale: str,
    *,
    coefficient: Optional[float] = None,
    floor: Optional[float] = None,
) -> Derivation:
    """target = coefficient (per 1000 kcal) x energy requirement."""
    if coefficient is None:
        coefficient = (
            _per_1000kcal(key, "male")
            if spec.biological_reference_sex == "male"
            else _per_1000kcal(key, "female")
            if spec.biological_reference_sex == "female"
            else (_per_1000kcal(key, "male") + _per_1000kcal(key, "female")) / 2
        )
    value = coefficient * spec.energy_kcal / 1000.0
    modifiers: list[str] = []
    if floor is not None and value < floor:
        value = floor
        modifiers.append(f"raised to the absolute floor of {floor} {unit}")
    return Derivation(
        key=key,
        label=label,
        value=value,
        unit=unit,
        method=Method.ENERGY_SCALED,
        formula=f"{coefficient:.3g} {unit}/1000 kcal x {spec.energy_kcal:.0f} kcal",
        inputs={"energy_kcal": round(spec.energy_kcal, 1),
                "coefficient_per_1000kcal": round(coefficient, 4)},
        citation=citation,
        rationale=rationale,
        modifiers=modifiers,
    )


def _weight_scaled(
    spec: PersonSpec,
    key: str,
    label: str,
    unit: str,
    citation: str,
    rationale: str,
    *,
    coefficient: Optional[float] = None,
    floor: Optional[float] = None,
) -> Derivation:
    """target = coefficient (per kg) x body weight."""
    if coefficient is None:
        coefficient = (
            _per_kg(key, "male")
            if spec.biological_reference_sex == "male"
            else _per_kg(key, "female")
            if spec.biological_reference_sex == "female"
            else (_per_kg(key, "male") + _per_kg(key, "female")) / 2
        )
    weight = spec.scaling_weight_kg
    value = coefficient * weight
    modifiers: list[str] = spec.weight_scaling_note()
    if floor is not None and value < floor:
        value = floor
        modifiers.append(f"raised to the absolute floor of {floor} {unit}")
    return Derivation(
        key=key,
        label=label,
        value=value,
        unit=unit,
        method=Method.WEIGHT_SCALED,
        formula=f"{coefficient:.4g} {unit}/kg x {weight:.1f} kg",
        inputs={"weight_kg": spec.weight_kg,
                "scaling_weight_kg": round(weight, 1),
                "coefficient_per_kg": round(coefficient, 4)},
        citation=citation,
        rationale=rationale,
        modifiers=modifiers,
    )


# ---- Energy-scaled B vitamins and fibre -------------------------------------

def derive_thiamin(spec: PersonSpec) -> Derivation:
    d = _energy_scaled(
        spec, "vitamin_b1_mg", "Vitamin B1 (Thiamin)", "mg",
        "[ICMR2020] water-soluble vitamins; [FAOWHO2004] ch.3",
        "Thiamin is a coenzyme in carbohydrate and branched-chain amino-acid "
        "metabolism, so the requirement tracks energy throughput. ICMR-NIN "
        "states the requirement directly per 1000 kcal.",
    )
    published = PUBLISHED_THIAMIN_PER_1000KCAL.get(spec.biological_reference_sex)
    if published:
        d.inputs["icmr_published_coefficient"] = published
    return d


def derive_riboflavin(spec: PersonSpec) -> Derivation:
    d = _energy_scaled(
        spec, "vitamin_b2_mg", "Vitamin B2 (Riboflavin)", "mg",
        "[ICMR2020] water-soluble vitamins; [FAOWHO2004] ch.3",
        "Riboflavin forms FMN/FAD, the flavin coenzymes of oxidative energy "
        "metabolism. ICMR-NIN derives the requirement per 1000 kcal from "
        "erythrocyte glutathione reductase activation coefficient studies.",
    )
    published = PUBLISHED_RIBOFLAVIN_PER_1000KCAL.get(spec.biological_reference_sex)
    if published:
        d.inputs["icmr_published_coefficient"] = published
    return d


def derive_niacin(spec: PersonSpec) -> Derivation:
    return _energy_scaled(
        spec, "vitamin_b3_mg", "Vitamin B3 (Niacin)", "mg NE",
        "[FAOWHO2004] ch.3; [ICMR2020] Tables 3-4",
        "Niacin equivalents are required in proportion to energy metabolised. "
        "FAO/WHO set 6.6 mg NE/1000 kcal; back-calculating the ICMR RDA gives "
        "6.64 (men) and 6.57 (women) mg NE/1000 kcal -- the same figure.",
        coefficient=NIACIN_MG_NE_PER_1000KCAL,
        floor=NIACIN_FLOOR_MG,
    )


def derive_fiber(spec: PersonSpec) -> Derivation:
    value = FIBER_G_PER_1000KCAL * spec.energy_kcal / 1000.0
    modifiers: list[str] = []
    if spec.conditions.has_any(GLYCAEMIC):
        value = max(value, 30.0)
        modifiers.append(
            "raised to at least 30 g/d for glycaemic control in diabetes/PCOS"
        )
    if spec.has_condition(CKD):
        modifiers.append(
            "high-fibre foods in CKD are often also high in potassium and "
            "phosphorus -- coordinate with the renal team"
        )
    return Derivation(
        key="fiber_g", label="Dietary Fibre", value=value, unit="g",
        method=Method.ENERGY_SCALED,
        formula=f"{FIBER_G_PER_1000KCAL} g/1000 kcal x {spec.energy_kcal:.0f} kcal",
        inputs={"energy_kcal": round(spec.energy_kcal, 1),
                "coefficient_per_1000kcal": FIBER_G_PER_1000KCAL},
        citation="[ICMR2020] ch.7.1 Dietary Fiber; [IOM2005]",
        rationale="ICMR-NIN recommends fibre against energy intake: 30 g per "
                  "2000 kcal. (The US DRI equivalent is 14 g/1000 kcal.)",
        modifiers=modifiers,
    )


def derive_vitamin_c(spec: PersonSpec) -> Derivation:
    d = _energy_scaled(
        spec, "vitamin_c_mg", "Vitamin C", "mg",
        "[ICMR2020] Tables 3-4 and iron chapter; [IOM2000]",
        "ICMR-NIN ties ascorbate density to energy intake and requires at "
        "least 20 mg/1000 kcal to keep non-haem iron absorption adequate on a "
        "cereal-pulse diet.",
    )
    value = d.value
    modifiers = list(d.modifiers)
    density_floor = VITAMIN_C_MIN_DENSITY_PER_1000KCAL * spec.energy_kcal / 1000.0
    if value < density_floor:
        value = density_floor
        modifiers.append("raised to the ICMR iron-absorption density floor of "
                         "20 mg/1000 kcal")
    if spec.smoking != "never":
        value += VITAMIN_C_SMOKER_ADDITION_MG
        modifiers.append(
            f"+{VITAMIN_C_SMOKER_ADDITION_MG:.0f} mg for smoking "
            f"({spec.smoking}) -- IOM 2000 additional requirement"
        )
    if spec.has_condition(ANAEMIA):
        value = max(value, 100.0)
        modifiers.append("raised to >=100 mg to maximise non-haem iron "
                         "absorption in anaemia")
    d.inputs["min_density_floor_mg"] = round(density_floor, 1)
    return Derivation(
        key=d.key, label=d.label, value=value, unit=d.unit, method=d.method,
        formula=d.formula, inputs=d.inputs, citation=d.citation,
        rationale=d.rationale, modifiers=modifiers,
    )


# ---- Weight-scaled vitamins and minerals ------------------------------------

def derive_vitamin_a(spec: PersonSpec) -> Derivation:
    d = _weight_scaled(
        spec, "vitamin_a_mcg", "Vitamin A", "mcg RAE",
        "[ICMR2020] Tables 3-4; [FAOWHO2004] ch.2",
        "Retinol requirement follows lean body size through hepatic store "
        "turnover. The two ICMR RDAs happen to be proportional to the two "
        "reference weights to within 0.7% (1000/65 = 15.4 and 840/55 = 15.3 "
        "mcg/kg), which fixes the coefficient but is only two points -- it is "
        "not evidence that the relationship stays linear far outside the "
        "reference range. Extrapolation is therefore bounded twice: per-kg "
        "scaling runs on adjusted body weight above BMI 30, and the result is "
        "capped at the tolerable upper intake level.",
    )
    modifiers = list(d.modifiers)
    value = d.value
    if spec.lactating:
        value += 350.0
        modifiers.append("+350 mcg for lactation (milk retinol output)")
    return Derivation(d.key, d.label, value, d.unit, d.method, d.formula,
                      d.inputs, d.citation, d.rationale, modifiers)


def derive_magnesium(spec: PersonSpec) -> Derivation:
    d = _weight_scaled(
        spec, "magnesium_mg", "Magnesium", "mg",
        "[ICMR2020] ch.8.2 Magnesium",
        "Magnesium is distributed with lean mass and bone, so the requirement "
        "scales with body size. The ICMR RDAs are body-weight proportional: "
        "440/65 = 6.77 and 370/55 = 6.73 mg/kg.",
    )
    modifiers = list(d.modifiers)
    value = d.value
    if spec.has_condition(CKD):
        modifiers.append("magnesium clearance falls in CKD -- do not "
                         "supplement without a serum magnesium check")
    return Derivation(d.key, d.label, value, d.unit, d.method, d.formula,
                      d.inputs, d.citation, d.rationale, modifiers)


def derive_choline(spec: PersonSpec) -> Derivation:
    d = _weight_scaled(
        spec, "choline_mg", "Choline", "mg",
        "[IOM1998] ch.12; [Zeisel2005]",
        "The IOM choline AI was set to prevent hepatic steatosis and is "
        "explicitly a per-kilogram figure: 550 mg (men) and 425 mg (women) "
        "both equal 7 mg/kg body weight/day.",
        coefficient=CHOLINE_MG_PER_KG,
    )
    modifiers = list(d.modifiers)
    value = d.value
    if spec.pregnant:
        value += 25.0
        modifiers.append("+25 mg for pregnancy (IOM AI 450 mg)")
    if spec.lactating:
        value += 125.0
        modifiers.append("+125 mg for lactation (IOM AI 550 mg)")
    if spec.has_condition(NAFLD):
        modifiers.append("choline adequacy is particularly relevant in fatty "
                         "liver disease")
    return Derivation(d.key, d.label, value, d.unit, d.method, d.formula,
                      d.inputs, d.citation, d.rationale, modifiers)


def derive_vitamin_k(spec: PersonSpec) -> Derivation:
    d = _weight_scaled(
        spec, "vitamin_k_mcg", "Vitamin K", "mcg",
        "US RDA (1989) body-weight basis; [IOM2001] sets an AI",
        "Phylloquinone requirement is conventionally expressed as 1 mcg/kg "
        "body weight/day. Note the IOM sets an Adequate Intake rather than an "
        "EAR, so this is an AI-grade estimate.",
        coefficient=VITAMIN_K_MCG_PER_KG,
        floor=VITAMIN_K_FLOOR_MCG,
    )
    modifiers = list(d.modifiers)
    if spec.on_medication("warfarin", "acitrom", "acenocoumarol"):
        modifiers.append(
            "on a vitamin K antagonist: the goal is a CONSISTENT daily intake "
            "near this value, not a low one. Do not change green-leafy intake "
            "without INR monitoring."
        )
    return Derivation(d.key, d.label, d.value, d.unit, d.method, d.formula,
                      d.inputs, d.citation, d.rationale, modifiers)


def derive_selenium(spec: PersonSpec) -> Derivation:
    coefficient = ICMR_ANCHOR["selenium_mcg"]["male"] / REFERENCE_WEIGHT_KG["male"]
    d = _weight_scaled(
        spec, "selenium_mcg", "Selenium", "mcg",
        "[ICMR2020] ch.11.2 Selenium; [FAOWHO2004] ch.15; [IOM2000]",
        "FAO/WHO derive selenium normative requirements by body weight from "
        "the intake needed to saturate plasma glutathione peroxidase. ICMR "
        "quotes a single flat adequate intake of 40 mcg for all adults; we "
        "scale that from the 65 kg reference by body weight, so a lighter "
        "adult receives proportionally less. The result stays above the "
        "FAO/WHO RNI of 26 mcg (women) and 34 mcg (men).",
        coefficient=coefficient,
        floor=30.0,
    )
    modifiers = list(d.modifiers)
    if spec.has_condition(HYPOTHYROID):
        modifiers.append("selenium supports deiodinase activity in thyroid "
                         "hormone conversion -- keep intake adequate, but do "
                         "not exceed the 400 mcg/d upper limit")
    return Derivation(d.key, d.label, d.value, d.unit, d.method, d.formula,
                      d.inputs, d.citation, d.rationale, modifiers)


def derive_copper(spec: PersonSpec) -> Derivation:
    #: ICMR-NIN 2020 ch.11.1 discusses copper separately and suggests ~1.7 mg/d
    #: as an adequate intake for Indian adults; FAO/WHO express copper
    #: requirements per kg body weight.
    coefficient = 1.7 / REFERENCE_WEIGHT_KG["male"]
    return _weight_scaled(
        spec, "copper_mg", "Copper", "mg",
        "[ICMR2020] ch.11.1 Copper, Manganese, Chromium; [FAOWHO2004] ch.14",
        "FAO/WHO express copper requirements per kilogram of body weight. "
        "Scaled from the ICMR suggested adequate intake of 1.7 mg for a 65 kg "
        "adult.",
        coefficient=coefficient,
    )


# ---- Nutrient-coupled targets -----------------------------------------------

def derive_vitamin_b6(spec: PersonSpec) -> Derivation:
    coupled = B6_MG_PER_G_PROTEIN * spec.protein_g
    anchor = spec.by_sex(ICMR_ANCHOR["vitamin_b6_mg"]["male"],
                         ICMR_ANCHOR["vitamin_b6_mg"]["female"])
    value = max(coupled, anchor)
    modifiers: list[str] = []
    if value == anchor and coupled < anchor:
        modifiers.append(
            "protein-coupled estimate was below the ICMR RDA, so the national "
            "recommendation is used as a floor"
        )
    if spec.on_medication("isoniazid", "inh", "hydralazine", "penicillamine"):
        value += 10.0
        modifiers.append(
            "+10 mg: isoniazid/hydralazine/penicillamine antagonise pyridoxine "
            "-- prophylaxis is usually prescribed, confirm dose with the "
            "treating clinician"
        )
    return Derivation(
        key="vitamin_b6_mg", label="Vitamin B6 (Pyridoxine)", value=value,
        unit="mg", method=Method.PROTEIN_COUPLED,
        formula=f"max({B6_MG_PER_G_PROTEIN} mg/g x {spec.protein_g:.0f} g protein, "
                f"ICMR RDA {anchor} mg)",
        inputs={"protein_g": round(spec.protein_g, 1),
                "mg_per_g_protein": B6_MG_PER_G_PROTEIN,
                "icmr_anchor_mg": anchor},
        citation="[Hansen2001]; [Bender1989]; [ICMR2020] Tables 3-4",
        rationale="B6 is the coenzyme for transamination, so the requirement "
                  "is classically expressed per gram of dietary protein "
                  "(EAR 0.016 mg/g, RDA 0.018-0.020 mg/g). IOM 1998 and EFSA "
                  "2016 both consider the linearity evidence weak, so the "
                  "coupling is applied only upward from the ICMR RDA.",
        modifiers=modifiers,
    )


def derive_vitamin_e(spec: PersonSpec, pufa_g: float) -> Derivation:
    value = VITAMIN_E_BASAL_MG + VITAMIN_E_MG_PER_G_PUFA * pufa_g
    return Derivation(
        key="vitamin_e_mg", label="Vitamin E (alpha-tocopherol)", value=value,
        unit="mg", method=Method.PUFA_COUPLED,
        formula=f"{VITAMIN_E_BASAL_MG} mg basal + "
                f"{VITAMIN_E_MG_PER_G_PUFA} mg/g x {pufa_g:.1f} g PUFA",
        inputs={"pufa_g": round(pufa_g, 2),
                "basal_mg": VITAMIN_E_BASAL_MG,
                "mg_per_g_pufa": VITAMIN_E_MG_PER_G_PUFA},
        citation="[Horwitt1974]; [Raederstorff2015]; [IOM2000]",
        rationale="Alpha-tocopherol's function is to terminate lipid "
                  "peroxidation chains in membrane PUFA, so the requirement "
                  "rises with PUFA intake. Horwitt's formulation is a basal "
                  "4 mg/d plus 0.4-0.6 mg per gram of dietary PUFA.",
        modifiers=[],
    )


def derive_chloride(spec: PersonSpec, sodium_mg: float) -> Derivation:
    value = sodium_mg * CHLORIDE_PER_SODIUM_MASS_RATIO
    return Derivation(
        key="chloride_mg", label="Chloride", value=value, unit="mg",
        method=Method.SODIUM_COUPLED,
        formula=f"{sodium_mg:.0f} mg Na x {CHLORIDE_PER_SODIUM_MASS_RATIO:.4f} "
                f"(equimolar, Cl 35.45 / Na 22.99)",
        inputs={"sodium_mg": round(sodium_mg, 1),
                "mass_ratio": round(CHLORIDE_PER_SODIUM_MASS_RATIO, 4)},
        citation="[IOM2005] ch.6; [EFSA2019]",
        rationale="Both the IOM and EFSA set chloride reference values "
                  "equimolar to sodium, because sodium chloride is the "
                  "dominant dietary source of each.",
        modifiers=["moves automatically with any sodium restriction applied"],
    )


def derive_phosphorus(spec: PersonSpec, calcium_mg: float) -> Derivation:
    value = calcium_mg * PHOSPHORUS_PER_CALCIUM_RATIO
    modifiers: list[str] = []
    # KDOQI 2020 (Ikizler et al., AJKD 76:S1) ties phosphate limits to serum
    # phosphate, not to a diagnosis. Phosphate retention becomes routine at
    # stage 4-5 and on dialysis, so the cap applies there; earlier stages get
    # the reason to check, not a restriction they may not need.
    if spec.conditions.advanced_ckd:
        value = min(value, 800.0)
        modifiers.append(
            "capped at 800 mg for advanced chronic kidney disease (stage 4-5 "
            "or dialysis) -- phosphate retention drives renal bone disease. "
            "Follow your nephrologist's individual limit."
        )
    elif spec.has_condition(CKD):
        modifiers.append(
            "not restricted: in earlier-stage kidney disease phosphate is "
            "limited only if serum phosphate is high (KDOQI 2020). Ask for it "
            "to be checked."
        )
    return Derivation(
        key="phosphorus_mg", label="Phosphorus", value=value, unit="mg",
        method=Method.CALCIUM_COUPLED,
        formula=f"{calcium_mg:.0f} mg Ca x {PHOSPHORUS_PER_CALCIUM_RATIO:.2f} "
                f"(1:1 dietary Ca:P)",
        inputs={"calcium_mg": round(calcium_mg, 1),
                "ca_p_ratio": PHOSPHORUS_PER_CALCIUM_RATIO},
        citation="[ICMR2020] ch.8.1 Calcium and Phosphorous",
        rationale="ICMR-NIN treats calcium and phosphorus jointly and "
                  "recommends an approximately 1:1 dietary mass ratio in "
                  "adults, so the phosphorus target follows calcium.",
        modifiers=modifiers,
    )


# ---- Factorial models --------------------------------------------------------

def derive_iron(spec: PersonSpec) -> Derivation:
    """
    Factorial model, exactly the structure ICMR-NIN and FAO/WHO describe:

        physiological requirement = basal losses + menstrual losses
        dietary requirement       = physiological requirement / bioavailability

    Basal loss is 0.014 mg/kg/day [Green1968]. Bioavailability is 8% on the
    ICMR reference Indian diet, adjusted for diet type. The EAR->RDA step uses
    the ICMR published ratio, which carries the right-skew that menstrual
    losses give the requirement distribution.
    """
    basal = IRON_BASAL_LOSS_MG_PER_KG * spec.scaling_weight_kg
    menstrual_median = IRON_MENSTRUAL_MEDIAN_MG if spec.menstruating else 0.0
    menstrual_upper = IRON_MENSTRUAL_P975_MG if spec.menstruating else 0.0

    diet_key = spec.diet_type if spec.diet_type in IRON_BIOAVAILABILITY else "vegetarian"
    bioavailability = IRON_BIOAVAILABILITY[diet_key]

    ear = (basal + menstrual_median) / bioavailability
    physiological_upper = basal + menstrual_upper

    if spec.menstruating:
        value = physiological_upper / bioavailability
        formula = (
            f"({basal:.2f} mg basal + {menstrual_upper:.2f} mg menstrual) "
            f"/ {bioavailability:.0%} absorption"
        )
    else:
        # Non-menstruating: apply the ICMR RDA:EAR ratio to carry the
        # inter-individual variability the committee assumed.
        ratio = (ICMR_ANCHOR["iron_mg"]["male"] / ICMR_EAR["iron_mg"]["male"])
        value = ear * ratio
        formula = (
            f"{basal:.2f} mg basal / {bioavailability:.0%} absorption "
            f"x {ratio:.2f} (ICMR RDA:EAR ratio)"
        )

    modifiers: list[str] = spec.weight_scaling_note()
    if diet_key == "vegan":
        modifiers.append(
            "vegan diet: absorption modelled at 6% (no haem iron, highest "
            "phytate load) rather than the 8% ICMR baseline"
        )
    elif diet_key == "non_vegetarian":
        modifiers.append(
            "non-vegetarian diet: absorption modelled at 10% because haem "
            "iron is absorbed several-fold better than non-haem iron"
        )
    if spec.has_condition(ANAEMIA):
        value = max(value, 27.0)
        modifiers.append(
            "raised to >=27 mg for diagnosed anaemia -- but treatment of "
            "anaemia is a medical decision; dietary iron alone rarely "
            "corrects an established deficit"
        )
    if spec.pregnant:
        value = max(value, 27.0)
        modifiers.append("pregnancy: ICMR recommends 27 mg/d")
    if spec.has_condition(HAEMOCHROMATOSIS, THAL_MAJOR):
        modifiers.append(
            "IRON OVERLOAD RISK: in haemochromatosis or transfusion-dependent "
            "thalassaemia, iron must be RESTRICTED, not met. No iron target is "
            "given -- follow your haematologist."
        )
    elif spec.has_condition(THAL_TRAIT):
        modifiers.append(
            "thalassaemia trait does not cause iron overload, so iron is not "
            "restricted. The trait can look like iron deficiency on a blood "
            "count -- confirm with ferritin before taking iron tablets."
        )
    elif spec.has_condition(THAL_UNSPECIFIED):
        modifiers.append(
            "thalassaemia type not stated: if it is thalassaemia major or "
            "needs transfusions, iron must be restricted and this target does "
            "not apply. Trait (minor) needs no restriction."
        )

    return Derivation(
        key="iron_mg", label="Iron", value=value, unit="mg",
        method=Method.FACTORIAL,
        formula=formula,
        inputs={
            "weight_kg": spec.weight_kg,
            "scaling_weight_kg": round(spec.scaling_weight_kg, 1),
            "basal_loss_mg": round(basal, 3),
            "basal_loss_mg_per_kg": IRON_BASAL_LOSS_MG_PER_KG,
            "menstrual_loss_mg": round(menstrual_upper, 2),
            "menstruating": spec.menstruating,
            "bioavailability": bioavailability,
            "diet_type": diet_key,
            "estimated_ear_mg": round(ear, 1),
        },
        citation="[ICMR2020] ch.9 Iron; [Green1968]; [FAOWHO2004] ch.13; "
                 "[Harvey2018]",
        rationale="Iron has no usable intake biomarker, so every expert body "
                  "uses the factorial method: sum obligatory losses, then "
                  "divide by dietary bioavailability. ICMR-NIN uses 8% "
                  "absorption for the Indian cereal-pulse diet, which is why "
                  "Indian iron RDAs are far higher than Western ones.",
        modifiers=modifiers,
    )


def derive_zinc(spec: PersonSpec) -> Derivation:
    """
    Body-weight-scaled physiological requirement divided by a diet-dependent
    absorption fraction. EFSA 2014 found adult zinc physiological requirements
    "closely related to body size, and sex differences were not detectable
    after adjustment for body weight"; IZiNCG expresses endogenous losses per
    kg. Absorption depends chiefly on the phytate:zinc molar ratio of the diet.
    """
    anchor = spec.by_sex(ICMR_ANCHOR["zinc_mg"]["male"],
                         ICMR_ANCHOR["zinc_mg"]["female"])
    weight_ratio = spec.scaling_weight_kg / spec.reference_weight
    diet_key = spec.diet_type if spec.diet_type in ZINC_DIET_MODIFIER else "vegetarian"
    diet_modifier = ZINC_DIET_MODIFIER[diet_key]
    value = anchor * weight_ratio * diet_modifier

    modifiers: list[str] = spec.weight_scaling_note()
    if diet_key == "vegan":
        modifiers.append(
            "vegan diet: +25% because a phytate:zinc molar ratio above ~18 "
            "roughly halves fractional zinc absorption (IZiNCG)"
        )
    elif diet_key == "non_vegetarian":
        modifiers.append(
            "non-vegetarian diet: -15% because animal protein improves zinc "
            "absorption"
        )
    if spec.has_condition(MALABSORPTION, IBD, CELIAC):
        modifiers.append("intestinal losses raise zinc needs in malabsorptive "
                         "conditions")

    return Derivation(
        key="zinc_mg", label="Zinc", value=value, unit="mg",
        method=Method.FACTORIAL,
        formula=f"ICMR {anchor} mg x (weight {spec.scaling_weight_kg:.1f}/"
                f"{spec.reference_weight:.0f} kg) x {diet_modifier:.2f} "
                f"(phytate load)",
        inputs={
            "icmr_anchor_mg": anchor,
            "weight_kg": spec.weight_kg,
            "scaling_weight_kg": round(spec.scaling_weight_kg, 1),
            "reference_weight_kg": spec.reference_weight,
            "weight_ratio": round(weight_ratio, 3),
            "diet_absorption_modifier": diet_modifier,
            "diet_type": diet_key,
        },
        citation="[ICMR2020] ch.10 Zinc; [IZiNCG2004]; [EFSA2014]; "
                 "[Gibson2016]",
        rationale="Zinc physiological requirements scale with body size, and "
                  "the dietary requirement is that figure divided by "
                  "fractional absorption, which is governed by the "
                  "phytate:zinc ratio of the diet -- roughly 26-34% on mixed "
                  "diets versus 18-25% on unrefined cereal diets.",
        modifiers=modifiers,
    )


# ---- Genuinely population-fixed values --------------------------------------
# These are kept because the requirement is real and clinically important, but
# we are explicit that the *mechanism* is not person-scalable. Saying so is
# more honest than inventing a scaling factor.

def derive_calcium(spec: PersonSpec) -> Derivation:
    value = 1000.0
    modifiers: list[str] = []
    rationale = (
        "ICMR-NIN derives calcium factorially from skeletal accretion and "
        "obligatory losses, but the adult result is a flat 1000 mg/d for both "
        "sexes -- it is not body-weight scaled. Age is the one modifier with "
        "an evidence base."
    )
    if spec.age > 60:
        value = 1200.0
        modifiers.append("1200 mg for age over 60 (accelerated bone loss)")
    if spec.age < 18:
        value = 1050.0
        modifiers.append("adolescent peak bone mass accrual")
    if spec.has_condition(OSTEOPOROSIS):
        value = max(value, 1200.0)
        modifiers.append("1200 mg for osteoporosis/osteopenia")
    if spec.pregnant or spec.lactating:
        value = max(value, 1200.0)
        modifiers.append("increased demand in pregnancy/lactation")
    if spec.on_medication("levothyroxine", "thyronorm", "eltroxin"):
        modifiers.append(
            "separate calcium-rich foods and supplements from levothyroxine "
            "by at least 4 hours -- calcium blocks its absorption"
        )
    return Derivation(
        key="calcium_mg", label="Calcium", value=value, unit="mg",
        method=Method.POPULATION_FIXED,
        formula="ICMR-NIN 2020 adult RDA, adjusted for age and bone status",
        inputs={"age": spec.age},
        citation="[ICMR2020] ch.8.1 Calcium and Phosphorous",
        rationale=rationale, modifiers=modifiers,
    )


def derive_vitamin_d(spec: PersonSpec) -> Derivation:
    value = 600.0
    modifiers: list[str] = []
    if spec.age > 60:
        value = 800.0
        modifiers.append("800 IU over age 60 (reduced cutaneous synthesis)")
    # The Endocrine Society's x1.5-3 for obesity is about adipose
    # sequestration, so the threshold is the one at which Asian Indians carry
    # that adiposity: BMI 25, not the WHO 30 (Misra 2009).
    if spec.bmi >= ASIAN_INDIAN_OBESITY_BMI:
        value *= 1.5
        modifiers.append(
            "x1.5 for BMI >= 25 (the Asian Indian obesity cut-off): vitamin D "
            "is sequestered in adipose tissue, so a given intake produces a "
            "lower serum 25(OH)D"
        )
    if spec.has_condition(OSTEOPOROSIS):
        value = max(value, 800.0)
        modifiers.append("raised for osteoporosis/osteopenia")
    if spec.has_condition(VITAMIN_D_DEFICIENCY):
        modifiers.append(
            "documented deficiency is treated with a prescribed loading "
            "regimen, not with diet -- this is a maintenance target only"
        )
    return Derivation(
        key="vitamin_d_iu", label="Vitamin D", value=value, unit="IU",
        method=Method.POPULATION_FIXED,
        formula="ICMR-NIN 2020 RDA 600 IU, adjusted for age and adiposity",
        inputs={"age": spec.age, "bmi": round(spec.bmi, 1)},
        citation="[ICMR2020] Tables 3-4",
        rationale="Vitamin D status is dominated by sunlight exposure and skin "
                  "synthesis rather than by body size, so no body-weight "
                  "formula exists. Adiposity is the one specification with a "
                  "quantified effect on requirement.",
        modifiers=modifiers,
    )


def derive_vitamin_b12(spec: PersonSpec) -> Derivation:
    value = 2.2
    modifiers: list[str] = []
    if spec.diet_type == "vegan":
        modifiers.append(
            "VEGAN DIET: B12 occurs naturally only in animal foods. This "
            "target cannot be met from unfortified plant foods -- a "
            "supplement or fortified food is required, not optional."
        )
    if spec.diet_type == "vegetarian":
        modifiers.append(
            "lacto-vegetarian diets supply B12 mainly from dairy; keep milk "
            "and curd intake consistent and consider periodic testing"
        )
    if spec.on_medication("metformin", "glycomet", "glucophage"):
        value = max(value, 2.4)
        modifiers.append(
            "long-term metformin lowers B12 absorption -- ICMR and the "
            "prescribing guidance both advise periodic B12 testing"
        )
    if spec.on_medication("omeprazole", "pantoprazole", "rabeprazole",
                          "esomeprazole", "ranitidine"):
        modifiers.append(
            "acid suppression reduces cleavage of protein-bound B12 from "
            "food; long-term users should have B12 checked"
        )
    if spec.age > 60:
        modifiers.append(
            "atrophic gastritis is common over 60 -- crystalline B12 from "
            "fortified food or supplements is absorbed better than "
            "food-bound B12"
        )
    if spec.pregnant:
        value = max(value, 2.5)
    if spec.lactating:
        value = max(value, 2.8)
    return Derivation(
        key="vitamin_b12_mcg", label="Vitamin B12", value=value, unit="mcg",
        method=Method.FACTORIAL,
        formula="obligatory loss ~1 mcg/d / ~50% absorption efficiency",
        inputs={"diet_type": spec.diet_type},
        citation="[ICMR2020] water-soluble vitamins: 'Factorial approach was "
                 "used for deriving Vitamin B12 requirements and the mean "
                 "daily excretion... of 1 ug/d was considered'",
        rationale="ICMR derives B12 factorially from obligatory daily "
                  "excretion divided by absorption efficiency. The result is "
                  "not body-weight dependent, but diet type and medication "
                  "are decisive for whether it can be met at all.",
        modifiers=modifiers,
    )


def derive_folate(spec: PersonSpec) -> Derivation:
    value = spec.by_sex(300.0, 220.0)
    modifiers: list[str] = []
    if spec.pregnant:
        value += 300.0
        modifiers.append(
            "+300 mcg for pregnancy. Peri-conceptional folic acid prevents "
            "neural tube defects and is prescribed as a supplement, not left "
            "to diet."
        )
    if spec.lactating:
        value += 100.0
        modifiers.append("+100 mcg for lactation")
    if spec.biological_reference_sex == "female" and 15 <= spec.age <= 45:
        modifiers.append(
            "women who could become pregnant are advised 400 mcg/d of folic "
            "acid before conception"
        )
    if spec.on_medication("methotrexate", "phenytoin", "eptoin",
                          "sulfasalazine", "trimethoprim"):
        modifiers.append(
            "this medication is a folate antagonist -- supplementation timing "
            "must be set by the prescriber, not adjusted independently"
        )
    if spec.alcohol in ("weekly", "daily"):
        modifiers.append("regular alcohol impairs folate absorption and "
                         "increases urinary loss")
    return Derivation(
        key="vitamin_b9_mcg", label="Folate (Vitamin B9)", value=value,
        unit="mcg DFE", method=Method.POPULATION_FIXED,
        formula="ICMR-NIN 2020 RDA by sex, plus life-stage additions",
        inputs={"sex": spec.sex, "age": spec.age},
        citation="[ICMR2020]: EAR derived from plasma folate >10 nmol/L; "
                 "RDA 300 mcg (men) and 220 mcg (women)",
        rationale="ICMR set folate from plasma folate and homocysteine data in "
                  "Indian adults rather than from a body-size relationship, so "
                  "no per-kg scaling is defensible.",
        modifiers=modifiers,
    )


def derive_iodine(spec: PersonSpec) -> Derivation:
    value = 150.0
    modifiers: list[str] = []
    if spec.pregnant:
        value = 250.0
        modifiers.append("250 mcg in pregnancy (ICMR adopts the IOM figure)")
    if spec.lactating:
        value = 250.0
        modifiers.append("250 mcg during lactation")
    if spec.has_condition(HYPERTHYROID):
        modifiers.append(
            "in hyperthyroidism, excess iodine can worsen thyrotoxicosis -- "
            "do not use iodine supplements without endocrinology advice"
        )
    if spec.has_condition(HYPOTHYROID):
        modifiers.append(
            "iodine-sufficient hypothyroidism is not corrected by more iodine; "
            "excess can aggravate autoimmune thyroiditis"
        )
    return Derivation(
        key="iodine_mcg", label="Iodine", value=value, unit="mcg",
        method=Method.POPULATION_FIXED,
        formula="ICMR-NIN 2020: 150 mcg/d retained for adults",
        inputs={},
        citation="[ICMR2020] ch.11.3 Iodine",
        rationale="Iodine requirement is set by thyroidal iodine accumulation "
                  "and turnover, which does not scale with body weight. India "
                  "meets it largely through universal salt iodisation.",
        modifiers=modifiers,
    )


def derive_sodium(spec: PersonSpec) -> Derivation:
    value = SODIUM_LIMIT_MG
    modifiers: list[str] = []
    if spec.has_condition(HYPERTENSION):
        value = 1500.0
        modifiers.append("1500 mg upper limit for hypertension")
    if spec.has_condition(CKD):
        value = min(value, 1500.0)
        modifiers.append("1500 mg upper limit for chronic kidney disease")
    if spec.has_condition(HEART_FAILURE):
        value = min(value, 1500.0)
        modifiers.append("1500 mg upper limit in heart failure")
    if spec.has_condition(CIRRHOSIS):
        value = min(value, 1500.0)
        modifiers.append("sodium restriction is central to ascites management")
    return Derivation(
        key="sodium_mg", label="Sodium (upper limit)", value=value, unit="mg",
        method=Method.POPULATION_FIXED,
        formula="WHO 2012 population limit, tightened for cardio-renal disease",
        inputs={},
        citation="[WHO2012]; adopted verbatim by [ICMR2020] ch.8.3",
        rationale="Sodium is a CEILING, not a target to reach. WHO recommends "
                  "under 2000 mg/day for adults; ICMR-NIN adopts this figure "
                  "directly. It is a blood-pressure-based limit, so it does "
                  "not scale with body size.",
        modifiers=modifiers,
    )


def derive_potassium(spec: PersonSpec) -> Derivation:
    value = POTASSIUM_TARGET_MG
    modifiers: list[str] = []
    if spec.has_condition(HYPERTENSION) and not spec.has_condition(CKD):
        value = 4000.0
        modifiers.append("raised to 4000 mg: potassium lowers blood pressure "
                         "and blunts the pressor effect of sodium")
    # KDOQI 2020: adjust dietary potassium to keep serum potassium normal,
    # rather than restricting every CKD patient. Restrict when the kidneys are
    # known to be failing to excrete it (stage 4-5, dialysis) or serum K is
    # already high; otherwise neither raise nor cut it.
    hyperkalaemic = spec.serum_potassium is not None and spec.serum_potassium > 5.0
    if spec.has_condition(CKD) and (spec.conditions.advanced_ckd or hyperkalaemic):
        value = min(value, 2500.0)
        modifiers.append(
            "RESTRICTED to 2500 mg for advanced kidney disease or high serum "
            "potassium -- impaired excretion makes hyperkalaemia a real "
            "arrhythmia risk. Your nephrologist's limit overrides this."
        )
    elif spec.has_condition(CKD):
        modifiers.append(
            "not restricted: in earlier-stage kidney disease potassium is "
            "limited only if serum potassium is high (KDOQI 2020). Ask for it "
            "to be checked, especially if you take an ACE inhibitor or ARB."
        )
    if spec.on_medication("lisinopril", "enalapril", "ramipril", "telmisartan",
                          "losartan", "spironolactone", "amiloride"):
        value = min(value, 3000.0)
        modifiers.append(
            "ACE inhibitors, ARBs and potassium-sparing diuretics raise serum "
            "potassium -- avoid potassium supplements and salt substitutes "
            "unless prescribed"
        )
    return Derivation(
        key="potassium_mg", label="Potassium", value=value, unit="mg",
        method=Method.POPULATION_FIXED,
        formula="WHO 2012 population target, adjusted for renal function and "
                "medication",
        inputs={},
        citation="[WHO2012]; adopted by [ICMR2020] ch.8.3",
        rationale="WHO recommends at least 3510 mg/day for adults, based on "
                  "blood-pressure and cardiovascular outcomes rather than on "
                  "body size.",
        modifiers=modifiers,
    )


def derive_omega3(spec: PersonSpec) -> Derivation:
    value = OMEGA3_G_PER_1000KCAL * spec.energy_kcal / 1000.0
    modifiers: list[str] = []
    if spec.diet_type in ("vegetarian", "vegan"):
        modifiers.append(
            "without fish, ALA from flaxseed, chia, walnut and mustard oil is "
            "the only dietary n-3 source; conversion of ALA to EPA/DHA is "
            "limited (roughly 5-10%), so keep intake at the upper end"
        )
    return Derivation(
        key="omega_3_g", label="Omega-3 (ALA)", value=value, unit="g",
        method=Method.ENERGY_SCALED,
        formula=f"{OMEGA3_G_PER_1000KCAL:.2f} g/1000 kcal x "
                f"{spec.energy_kcal:.0f} kcal",
        inputs={"energy_kcal": round(spec.energy_kcal, 1),
                "coefficient_per_1000kcal": round(OMEGA3_G_PER_1000KCAL, 3)},
        citation="[ICMR2020] ch.6 Fats and Oils: 2.2 g/d n-3 for the "
                 "reference adult",
        rationale="Essential fatty acid needs are expressed as a share of "
                  "energy, so they scale with the energy prescription. ICMR "
                  "recommends an n-6:n-3 ratio near 3:1.",
        modifiers=modifiers,
    )


def derive_omega6(spec: PersonSpec) -> Derivation:
    value = OMEGA6_G_PER_1000KCAL * spec.energy_kcal / 1000.0
    return Derivation(
        key="omega_6_g", label="Omega-6 (LA)", value=value, unit="g",
        method=Method.ENERGY_SCALED,
        formula=f"{OMEGA6_G_PER_1000KCAL:.2f} g/1000 kcal x "
                f"{spec.energy_kcal:.0f} kcal",
        inputs={"energy_kcal": round(spec.energy_kcal, 1),
                "coefficient_per_1000kcal": round(OMEGA6_G_PER_1000KCAL, 3)},
        citation="[ICMR2020] ch.6 Fats and Oils: 6.6 g/d n-6 for the "
                 "reference adult",
        rationale="Linoleic acid requirement is energy-proportional. Indian "
                  "diets are usually n-6 replete from cooking oils; the "
                  "practical goal is not to exceed this while raising n-3.",
        modifiers=["most Indian cooking oils are n-6 rich -- this is a target "
                   "to meet, not to exceed"],
    )


def derive_water(spec: PersonSpec) -> Derivation:
    """
    Fluid target, with restriction applied as a number rather than as advice.

    Previously a person with heart failure or advanced kidney disease was shown
    33 ml/kg like everyone else -- 6.6 L for a 200 kg patient -- with a
    paragraph underneath suggesting they might need less. A target that is
    contraindicated for the person reading it is not made safe by a caveat
    below it, so the restriction now lowers the number.
    """
    weight = spec.scaling_weight_kg
    value = WATER_ML_PER_KG * weight
    modifiers: list[str] = spec.weight_scaling_note()

    restricted = False
    for applies, ceiling, label in FLUID_RESTRICTIONS:
        if applies(spec) and value > ceiling:
            value = ceiling
            restricted = True
            modifiers.append(
                f"FLUID RESTRICTED to {ceiling:.0f} ml for {label}. This is the "
                f"usual starting allowance, not a personal prescription -- your "
                f"clinician sets the real number from your urine output, weight "
                f"and sodium, and it may be lower."
            )
            break

    if spec.has_condition(KIDNEY_STONES):
        if restricted:
            modifiers.append(
                "high fluid intake would normally be advised for stone "
                "prevention, but the restriction above takes precedence -- "
                "raise this only on your clinician's instruction"
            )
        else:
            value = max(value, 3000.0)
            modifiers.append("raised to >=3 L to lower urinary saturation in "
                             "stone formers")

    if value > MAX_SAFE_WATER_ML and not restricted:
        modifiers.append(
            f"capped at {MAX_SAFE_WATER_ML:.0f} ml: sustained intake beyond "
            f"this can outrun renal free-water clearance and cause dilutional "
            f"hyponatraemia. Drink to thirst; more is not better."
        )
        value = MAX_SAFE_WATER_ML

    return Derivation(
        key="water_ml", label="Water", value=value, unit="ml",
        method=Method.WEIGHT_SCALED,
        formula=f"{WATER_ML_PER_KG} ml/kg x {weight:.1f} kg",
        inputs={"weight_kg": spec.weight_kg,
                "scaling_weight_kg": round(weight, 1),
                "fluid_restricted": restricted,
                "ml_per_kg": WATER_ML_PER_KG},
        citation="[IOM2005]; [ICMR2020]",
        rationale="Total water needs track body mass and energy turnover; "
                  "30-35 ml/kg/day is the standard clinical estimate. Hot and "
                  "humid conditions or physical work raise it further.",
        modifiers=modifiers,
    )


# =============================================================================
# Carbohydrate quality -- what glycemic index/load actually are
# =============================================================================

def carbohydrate_quality_guidance(spec: PersonSpec) -> dict[str, Any]:
    """
    Glycemic index and glycemic load were previously presented as personal
    nutrient *targets* with fixed values (GI 55, GL 80). That is a category
    error: GI is a property of a food, measured against a glucose reference,
    and GL is a property of a portion. Neither is a quantity a person requires,
    and neither can be derived from a person's specifications.

    They are still clinically useful, so they are returned as explicit
    *guidance* rather than as a target with a number attached to it.
    """
    diabetic = spec.conditions.has_any(GLYCAEMIC)
    return {
        "applies": True,
        "priority": "high" if diabetic else "standard",
        "guidance": (
            "Prefer low-glycemic-index carbohydrate sources and keep the "
            "glycemic load of each meal moderate by controlling portion size."
            + (" This matters most for you given your glycaemic condition."
               if diabetic else "")
        ),
        "practical_steps": [
            "Choose whole millets (ragi, bajra, jowar), whole wheat and hand-"
            "pounded or parboiled rice over polished white rice and maida.",
            "Pair every carbohydrate with protein or fibre -- dal with rice, "
            "curd with paratha, sprouts with poha.",
            "Eat vegetables and salad before the rice or roti in a meal.",
            "Cool and reheat rice and potato where practical: retrograded "
            "starch behaves partly like fibre.",
            "Keep fruit whole rather than juiced.",
        ],
        "note": (
            "Glycemic index is a property of a food, not a daily requirement, "
            "so no personal target value is shown. It is measured in a "
            "laboratory against a glucose standard and varies with cooking, "
            "ripeness and what else is on the plate."
        ),
        "citation": "[ICMR2020] ch.7.2 Carbohydrates",
    }


# =============================================================================
# Removal register -- surfaced in the API so the change is auditable
# =============================================================================

REMOVED_NUTRIENTS: dict[str, dict[str, str]] = {
    "chromium_mcg": {
        "label": "Chromium",
        "reason": "No derivation method exists. IOM 2001 found the evidence "
                  "insufficient to set an EAR and based the Adequate Intake "
                  "on estimated mean intakes of healthy populations, so any "
                  "'personalised' chromium figure would be invented.",
        "citation": "[IOM2001] ch.6 Chromium",
    },
    "manganese_mg": {
        "label": "Manganese",
        "reason": "No derivation method exists. IOM 2001: 'There were "
                  "insufficient data to set an Estimated Average Requirement "
                  "for manganese. An Adequate Intake was set based on median "
                  "intakes reported from the FDA Total Diet Study.' A wide "
                  "range of intakes produces manganese balance.",
        "citation": "[IOM2001] ch.10 Manganese",
    },
    "molybdenum_mcg": {
        "label": "Molybdenum",
        "reason": "Derived only from balance studies at fixed intakes, with no "
                  "relationship to body size or energy turnover. Dietary "
                  "molybdenum deficiency has never been observed in healthy "
                  "people eating ordinary diets.",
        "citation": "[IOM2001] ch.11 Molybdenum",
    },
    "vitamin_b7_mcg": {
        "label": "Biotin (Vitamin B7)",
        "reason": "No derivation method exists. IOM 1998 set an Adequate "
                  "Intake only; there is no EAR and no scaling relationship "
                  "to any person-level specification.",
        "citation": "[IOM1998] ch.11 Biotin",
    },
    "vitamin_b5_mg": {
        "label": "Pantothenic Acid (Vitamin B5)",
        "reason": "No derivation method exists. IOM 1998 set a flat Adequate "
                  "Intake of 5 mg/d from urinary excretion replacement and "
                  "stated the data 'can only be used to support the adequacy "
                  "of the AI and not to set an EAR and RDA'.",
        "citation": "[IOM1998] ch.10 Pantothenic Acid",
    },
    "glycemic_index": {
        "label": "Glycemic Index",
        "reason": "Not a nutrient requirement. GI is a laboratory property of "
                  "a food measured against a glucose reference, not a daily "
                  "amount a person needs. Replaced by explicit carbohydrate-"
                  "quality guidance.",
        "citation": "[ICMR2020] ch.7.2 Carbohydrates",
    },
    "glycemic_load": {
        "label": "Glycemic Load",
        "reason": "Not a nutrient requirement. GL describes a portion of food, "
                  "and no expert body sets a personal daily GL requirement "
                  "derived from body specifications. Replaced by explicit "
                  "carbohydrate-quality guidance.",
        "citation": "[ICMR2020] ch.7.2 Carbohydrates",
    },
}


# =============================================================================
# Engine
# =============================================================================

def build_targets(spec: PersonSpec) -> tuple[dict[str, float], dict[str, dict]]:
    """
    Compute every derivable micronutrient target for this person.

    Returns
    -------
    targets : {nutrient_key: value}
        Flat, JSON-serialisable numbers for the meal planner and the UI.
    derivations : {nutrient_key: provenance dict}
        Method, formula, inputs, citation, rationale and modifiers for each,
        so the UI can explain any number and a reviewer can audit it.
    """
    derivations: list[Derivation] = []

    # Order matters: coupled nutrients consume earlier results.
    derivations.append(derive_thiamin(spec))
    derivations.append(derive_riboflavin(spec))
    derivations.append(derive_niacin(spec))
    derivations.append(derive_vitamin_b6(spec))
    derivations.append(derive_folate(spec))
    derivations.append(derive_vitamin_b12(spec))
    derivations.append(derive_vitamin_c(spec))
    derivations.append(derive_vitamin_a(spec))
    derivations.append(derive_vitamin_d(spec))
    derivations.append(derive_vitamin_k(spec))

    derivations.append(derive_calcium(spec))
    derivations.append(derive_magnesium(spec))
    derivations.append(derive_iron(spec))
    derivations.append(derive_zinc(spec))
    derivations.append(derive_selenium(spec))
    derivations.append(derive_copper(spec))
    derivations.append(derive_iodine(spec))

    sodium = derive_sodium(spec)
    derivations.append(sodium)
    derivations.append(derive_potassium(spec))
    derivations.append(derive_chloride(spec, sodium.value))

    calcium = next(d for d in derivations if d.key == "calcium_mg")
    derivations.append(derive_phosphorus(spec, calcium.value))

    omega3 = derive_omega3(spec)
    omega6 = derive_omega6(spec)
    derivations.append(omega3)
    derivations.append(omega6)
    derivations.append(derive_vitamin_e(spec, omega3.value + omega6.value))

    derivations.append(derive_choline(spec))
    derivations.append(derive_fiber(spec))
    derivations.append(derive_water(spec))

    targets: dict[str, float] = {}
    provenance: dict[str, dict] = {}
    iron_overload = spec.has_condition(HAEMOCHROMATOSIS, THAL_MAJOR)
    for d in derivations:
        # Every target passes the safety ceiling before it reaches anyone.
        d = apply_upper_limit(spec, d)
        if d.key == "iron_mg" and iron_overload:
            # An iron *target* is the wrong instruction when iron must be
            # restricted. The provenance stays, so the UI can say why.
            provenance[d.key] = d.as_dict()
            provenance[d.key].update(value=None, status="not_applicable")
            continue
        targets[d.key] = _round_sensibly(d.value, d.unit)
        provenance[d.key] = d.as_dict()
        provenance[d.key]["value"] = targets[d.key]

    return targets, provenance


def _round_sensibly(value: float, unit: str) -> float:
    """Round to a precision that reflects how precisely we actually know it."""
    if value >= 1000:
        return round(value / 10) * 10.0
    if value >= 100:
        return round(value)
    if value >= 10:
        return round(value, 1)
    return round(value, 2)


#: Units for every nutrient the engine can emit.
MICRONUTRIENT_UNITS: dict[str, str] = {
    "vitamin_a_mcg": "mcg RAE",
    "vitamin_b1_mg": "mg",
    "vitamin_b2_mg": "mg",
    "vitamin_b3_mg": "mg NE",
    "vitamin_b6_mg": "mg",
    "vitamin_b9_mcg": "mcg DFE",
    "vitamin_b12_mcg": "mcg",
    "vitamin_c_mg": "mg",
    "vitamin_d_iu": "IU",
    "vitamin_e_mg": "mg",
    "vitamin_k_mcg": "mcg",
    "calcium_mg": "mg",
    "iron_mg": "mg",
    "magnesium_mg": "mg",
    "zinc_mg": "mg",
    "potassium_mg": "mg",
    "sodium_mg": "mg",
    "selenium_mcg": "mcg",
    "copper_mg": "mg",
    "phosphorus_mg": "mg",
    "iodine_mcg": "mcg",
    "chloride_mg": "mg",
    "choline_mg": "mg",
    "omega_3_g": "g",
    "omega_6_g": "g",
    "fiber_g": "g",
    "water_ml": "ml",
}

#: Nutrients where MORE is not better -- the target itself is a ceiling.
UPPER_LIMIT_NUTRIENTS = frozenset({"sodium_mg"})


@dataclass(frozen=True)
class UpperLimit:
    """
    A tolerable upper intake level: the highest habitual daily intake likely to
    pose no risk of adverse effects. It is a safety ceiling, not a target, and
    it is not the dose at which harm begins.
    """

    value: float
    #: "total"        -- the UL covers all sources, so a target above it is
    #:                   itself unsafe and must be capped.
    #: "supplemental" -- the UL was set on the supplemental or fortificant form
    #:                   only (folic acid, nicotinic acid, magnesium salts,
    #:                   alpha-tocopherol). No adverse effects have been
    #:                   attributed to these nutrients in food, so capping a
    #:                   food-based target at them would be wrong. Reported as
    #:                   a supplementation warning instead.
    basis: str
    citation: str
    note: str = ""


#: [IOM1997] through [IOM2011] DRI series, adults 19+. Where ICMR-NIN has not
#: published its own upper level the IOM figure is used, which is what
#: ICMR-NIN 2020 itself does for most micronutrients.
TOLERABLE_UPPER_LIMITS: dict[str, UpperLimit] = {
    "vitamin_a_mcg": UpperLimit(
        3000.0, "total", "[IOM2001]",
        "Set on preformed retinol (teratogenicity and hepatotoxicity). "
        "Provitamin A carotenoids from vegetables carry no such limit, so a "
        "carotenoid-rich vegetarian diet is not the concern here -- retinol "
        "supplements, liver and fortified oils are.",
    ),
    "vitamin_d_iu": UpperLimit(4000.0, "total", "[IOM2011]"),
    "vitamin_c_mg": UpperLimit(
        2000.0, "total", "[IOM2000]",
        "Osmotic diarrhoea and gastrointestinal upset, not systemic toxicity.",
    ),
    "vitamin_b6_mg": UpperLimit(
        100.0, "total", "[IOM1998]",
        "Sensory peripheral neuropathy on chronic high-dose pyridoxine.",
    ),
    "iron_mg": UpperLimit(
        45.0, "total", "[IOM2001]",
        "Gastrointestinal distress. Far lower in haemochromatosis or "
        "transfusion-dependent thalassaemia, where iron must be restricted.",
    ),
    "zinc_mg": UpperLimit(
        40.0, "total", "[IOM2001]",
        "Chronic excess zinc induces metallothionein and causes secondary "
        "copper deficiency.",
    ),
    "selenium_mcg": UpperLimit(400.0, "total", "[IOM2000]", "Selenosis."),
    "copper_mg": UpperLimit(10.0, "total", "[IOM2001]", "Hepatotoxicity."),
    "iodine_mcg": UpperLimit(
        1100.0, "total", "[IOM2001]",
        "Excess iodine causes thyroid dysfunction in both directions.",
    ),
    "phosphorus_mg": UpperLimit(4000.0, "total", "[IOM1997]"),
    "choline_mg": UpperLimit(
        3500.0, "total", "[IOM1998]", "Hypotension and fishy body odour."
    ),

    # ---- supplemental-form limits: reported, never used to cap food --------
    "magnesium_mg": UpperLimit(
        350.0, "supplemental", "[IOM1997]",
        "Applies to magnesium salts in supplements and laxatives, which cause "
        "osmotic diarrhoea. Magnesium in food has no upper level.",
    ),
    "vitamin_b9_mcg": UpperLimit(
        1000.0, "supplemental", "[IOM1998]",
        "Applies to synthetic folic acid, which can mask the haematological "
        "signs of B12 deficiency while neurological damage continues. Food "
        "folate has no upper level.",
    ),
    "vitamin_b3_mg": UpperLimit(
        35.0, "supplemental", "[IOM1998]",
        "Applies to nicotinic acid taken as a supplement (flushing). Niacin "
        "from food, and niacin equivalents from tryptophan, have no upper "
        "level.",
    ),
    "vitamin_e_mg": UpperLimit(
        1000.0, "supplemental", "[IOM2000]",
        "Applies to supplemental alpha-tocopherol (haemorrhagic effects).",
    ),
}


def upper_limit_for(key: str, spec: PersonSpec) -> Optional[UpperLimit]:
    """The upper level that applies to this person, where it depends on life stage."""
    if key == "calcium_mg":
        # [IOM2011]: 2500 mg for 19-50 y, 2000 mg from 51 y, where the evidence
        # for hypercalcaemia and kidney stones at high intakes is stronger.
        return UpperLimit(2000.0 if spec.age >= 51 else 2500.0, "total", "[IOM2011]")
    if key == "vitamin_a_mcg" and (spec.pregnant or spec.lactating):
        return UpperLimit(
            3000.0, "total", "[IOM2001]",
            "Preformed vitamin A is teratogenic. The limit is not relaxed for "
            "the lactation increment, which should come from carotenoids.",
        )
    return TOLERABLE_UPPER_LIMITS.get(key)


def apply_upper_limit(spec: PersonSpec, d: Derivation) -> Derivation:
    """
    Enforce the tolerable upper intake level on a derived target.

    Without this the engine could prescribe an intake that is itself the
    hazard: at 200 kg it produced 60.5 mg of iron (1.34x the upper level),
    52.3 mg of zinc (1.31x) and 3080 mcg RAE of vitamin A (1.03x). Those
    numbers came from multiplying a per-kg coefficient by a large number, not
    from any observed requirement. Where requirement and ceiling conflict the
    ceiling wins, and the conflict is stated rather than quietly resolved.
    """
    ul = upper_limit_for(d.key, spec)
    if ul is None or d.key in UPPER_LIMIT_NUTRIENTS:
        return d
    if d.upper_limit is not None:
        # Already guarded. Re-running would compare the capped value against
        # the cap, find it equal, and quietly erase the record that a cap was
        # applied at all.
        return d

    modifiers = list(d.modifiers)
    value = d.value
    capped = False

    if ul.basis == "total" and d.value > ul.value:
        modifiers.append(
            f"CAPPED at the tolerable upper intake level of {ul.value:g} "
            f"{d.unit} {ul.citation}. The requirement model asked for "
            f"{d.value:.1f} {d.unit}; an intake above the upper level carries "
            f"risk of its own, so the ceiling takes precedence. {ul.note}".strip()
        )
        value = ul.value
        capped = True
    elif ul.basis == "supplemental" and d.value > ul.value:
        modifiers.append(
            f"This target exceeds the {ul.value:g} {d.unit} upper level "
            f"{ul.citation}, which applies to supplements and fortificants "
            f"only and is not a limit on this nutrient in food -- so the "
            f"target stands. Do not add a supplement on top of it. {ul.note}"
        )

    return replace(
        d,
        value=value,
        modifiers=modifiers,
        upper_limit=ul.value,
        upper_limit_basis=ul.basis,
        upper_limit_citation=ul.citation,
        capped_at_upper_limit=capped,
        uncapped_value=round(d.value, 2) if capped else None,
    )
