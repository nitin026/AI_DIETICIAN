"""
services/conditions.py
======================

One vocabulary for medical conditions, shared by every rule in the app.

Conditions arrive as free text ("Type 2 Diabetes", "T2DM", "sugar", "BP",
"CKD on HD", "low bp", "pathri"). Each module used to test them with its own
substring check, and they disagreed:

* nutrition_service matched only the exact key "type-2 diabetes", so "diabetes",
  "Type 2 Diabetes" and "T2DM" got the default 57% carbohydrate split;
* micronutrient_models matched "bp" as a substring, so "low bp" restricted salt
  for a hypotensive patient, and "renal" restricted potassium and phosphorus for
  someone with kidney stones -- for whom potassium citrate is protective;
* "CKD" missed the protein rule but hit the potassium rule, so one plan
  contradicted itself.

`parse_conditions()` turns the free text into canonical codes once. Phrases are
matched on whole words, longest first, and a matched span is consumed, so "low
bp" is read as hypotension and its "bp" can no longer also mean hypertension.
Text that matches nothing is returned as `unrecognised`, so the caller can tell
the user instead of silently ignoring it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ── Canonical codes ─────────────────────────────────────────────────────────

T2DM = "type_2_diabetes"
T1DM = "type_1_diabetes"
GDM = "gestational_diabetes"
DIABETES_UNSPECIFIED = "diabetes_unspecified"
PREDIABETES = "prediabetes"
INSULIN_RESISTANCE = "insulin_resistance"
PCOS = "pcos"
HYPERTENSION = "hypertension"
HYPOTENSION = "hypotension"
CKD = "chronic_kidney_disease"
DIALYSIS = "dialysis"
KIDNEY_STONES = "kidney_stones"
HYPOTHYROID = "hypothyroidism"
HYPERTHYROID = "hyperthyroidism"
NAFLD = "fatty_liver"
CIRRHOSIS = "cirrhosis"
DYSLIPIDAEMIA = "high_cholesterol"
HIGH_TG = "high_triglycerides"
CAD = "coronary_artery_disease"
HEART_FAILURE = "heart_failure"
ANAEMIA = "anaemia"
THAL_MAJOR = "thalassaemia_major"
THAL_TRAIT = "thalassaemia_trait"
THAL_UNSPECIFIED = "thalassaemia_unspecified"
HAEMOCHROMATOSIS = "haemochromatosis"
CELIAC = "celiac_disease"
GLUTEN_SENSITIVITY = "gluten_sensitivity"
IBS = "irritable_bowel_syndrome"
IBD = "inflammatory_bowel_disease"
MALABSORPTION = "malabsorption"
GOUT = "gout"
OSTEOPOROSIS = "osteoporosis"
VITAMIN_D_DEFICIENCY = "vitamin_d_deficiency"
B12_DEFICIENCY = "vitamin_b12_deficiency"
OBESITY = "obesity"
OVERWEIGHT = "overweight"
UNDERWEIGHT = "underweight"
EATING_DISORDER = "eating_disorder"
GERD = "acid_reflux"
TUBERCULOSIS = "tuberculosis"

#: Any form of diabetes. Most rules care that glucose is the problem, not which
#: kind; the ones that do care (insulin, pregnancy) test the specific code.
DIABETES = frozenset({T2DM, T1DM, GDM, DIABETES_UNSPECIFIED})
#: Conditions managed by limiting carbohydrate load and glycaemic index.
GLYCAEMIC = DIABETES | {PREDIABETES, INSULIN_RESISTANCE, PCOS}
THALASSAEMIA = frozenset({THAL_MAJOR, THAL_TRAIT, THAL_UNSPECIFIED})

#: Human-readable names, used in notes shown to the user.
LABELS: dict[str, str] = {
    T2DM: "type 2 diabetes", T1DM: "type 1 diabetes", GDM: "gestational diabetes",
    DIABETES_UNSPECIFIED: "diabetes (type not stated)", PREDIABETES: "prediabetes",
    INSULIN_RESISTANCE: "insulin resistance", PCOS: "PCOS", HYPERTENSION: "high blood pressure",
    HYPOTENSION: "low blood pressure", CKD: "chronic kidney disease", DIALYSIS: "dialysis",
    KIDNEY_STONES: "kidney stones", HYPOTHYROID: "hypothyroidism", HYPERTHYROID: "hyperthyroidism",
    NAFLD: "fatty liver", CIRRHOSIS: "cirrhosis", DYSLIPIDAEMIA: "high cholesterol",
    HIGH_TG: "high triglycerides", CAD: "coronary artery disease", HEART_FAILURE: "heart failure",
    ANAEMIA: "anaemia", THAL_MAJOR: "thalassaemia major", THAL_TRAIT: "thalassaemia trait",
    THAL_UNSPECIFIED: "thalassaemia (type not stated)", HAEMOCHROMATOSIS: "haemochromatosis",
    CELIAC: "coeliac disease", GLUTEN_SENSITIVITY: "gluten sensitivity", IBS: "IBS",
    IBD: "inflammatory bowel disease", MALABSORPTION: "malabsorption", GOUT: "gout",
    OSTEOPOROSIS: "osteoporosis", VITAMIN_D_DEFICIENCY: "vitamin D deficiency",
    B12_DEFICIENCY: "vitamin B12 deficiency", OBESITY: "obesity", OVERWEIGHT: "overweight",
    UNDERWEIGHT: "underweight", EATING_DISORDER: "an eating disorder", GERD: "acid reflux",
    TUBERCULOSIS: "tuberculosis",
}

# ── Vocabulary ──────────────────────────────────────────────────────────────
# phrase -> codes. Phrases are written in normalised form (lowercase, single
# spaces, no punctuation). Hindi in Devanagari and common Hinglish are included
# because that is how many users describe their own conditions.

_VOCABULARY: dict[str, tuple[str, ...]] = {}


def _add(codes: tuple[str, ...] | str, *phrases: str) -> None:
    codes = (codes,) if isinstance(codes, str) else codes
    for phrase in phrases:
        _VOCABULARY[phrase] = codes


_add(T2DM, "type 2 diabetes", "type ii diabetes", "type two diabetes", "t2dm", "t2d", "dm2",
     "dm 2", "dm type 2", "niddm", "type 2 diabetes mellitus", "type 2 dm", "diabetes type 2")
_add(T1DM, "type 1 diabetes", "type i diabetes", "type one diabetes", "t1dm", "t1d", "dm1",
     "iddm", "juvenile diabetes", "type 1 dm", "diabetes type 1", "lada")
_add(GDM, "gestational diabetes", "gdm", "pregnancy diabetes", "diabetes in pregnancy")
_add(DIABETES_UNSPECIFIED, "diabetes", "diabetes mellitus", "diabetic", "dm", "sugar",
     "high sugar", "sugar problem", "sugar ki bimari", "madhumeh", "madhumeha",
     "मधुमेह", "शुगर", "डायबिटीज")
_add(PREDIABETES, "prediabetes", "pre diabetes", "prediabetic", "pre diabetic",
     "impaired fasting glucose", "impaired glucose tolerance", "ifg", "igt",
     "borderline diabetes", "borderline sugar")
_add(INSULIN_RESISTANCE, "insulin resistance", "insulin resistant")
_add(PCOS, "pcos", "pcod", "polycystic ovary", "polycystic ovaries", "polycystic ovarian syndrome",
     "polycystic ovary syndrome", "polycystic ovarian disease")
_add(HYPERTENSION, "hypertension", "high blood pressure", "high bp", "bp", "htn", "blood pressure",
     "bp problem", "bp ki problem", "उच्च रक्तचाप", "हाई बीपी", "बीपी")
_add(HYPOTENSION, "hypotension", "low blood pressure", "low bp", "लो बीपी")
_add(CKD, "chronic kidney disease", "ckd", "kidney disease", "renal disease", "renal failure",
     "kidney failure", "chronic renal failure", "crf", "renal insufficiency", "nephropathy",
     "kidney problem", "weak kidney", "kidney weak", "किडनी की बीमारी", "किडनी फेल")
_add((CKD, DIABETES_UNSPECIFIED), "diabetic kidney disease", "diabetic nephropathy")
_add((CKD, DIALYSIS), "dialysis", "haemodialysis", "hemodialysis", "peritoneal dialysis", "capd",
     "on hd", "on pd", "ckd on hd", "ckd on pd", "ckd 5d", "esrd", "end stage renal disease",
     "end stage kidney disease")
_add(KIDNEY_STONES, "kidney stone", "kidney stones", "renal stone", "renal stones", "renal calculi",
     "renal calculus", "nephrolithiasis", "urolithiasis", "stone in kidney", "pathri", "pathari",
     "पथरी")
_add(HYPOTHYROID, "hypothyroidism", "hypothyroid", "hashimoto", "hashimotos", "hashimoto thyroiditis",
     "underactive thyroid", "thyroid", "thyroid problem", "low thyroid", "थायराइड")
_add(HYPERTHYROID, "hyperthyroidism", "hyperthyroid", "graves", "graves disease",
     "overactive thyroid", "thyrotoxicosis")
_add(NAFLD, "fatty liver", "nafld", "masld", "nash", "mash", "hepatic steatosis",
     "fatty liver disease", "non alcoholic fatty liver disease")
_add(CIRRHOSIS, "cirrhosis", "liver cirrhosis", "ascites")
_add(DYSLIPIDAEMIA, "high cholesterol", "cholesterol", "hypercholesterolemia", "hypercholesterolaemia",
     "dyslipidemia", "dyslipidaemia", "high ldl", "hyperlipidemia", "hyperlipidaemia")
_add(HIGH_TG, "high triglycerides", "triglycerides", "hypertriglyceridemia",
     "hypertriglyceridaemia", "high tg")
_add(CAD, "coronary artery disease", "cad", "heart disease", "ischaemic heart disease",
     "ischemic heart disease", "ihd", "angina", "heart attack", "myocardial infarction", "stent",
     "bypass surgery")
_add(HEART_FAILURE, "heart failure", "cardiac failure", "chf", "congestive heart failure",
     "cardiomyopathy", "hfref", "hfpef")
_add(ANAEMIA, "anaemia", "anemia", "iron deficiency", "iron deficiency anaemia",
     "iron deficiency anemia", "low hemoglobin", "low haemoglobin", "low hb", "khoon ki kami",
     "खून की कमी")
_add(THAL_MAJOR, "thalassemia major", "thalassaemia major", "transfusion dependent thalassemia",
     "transfusion dependent thalassaemia", "thalassemia intermedia", "thalassaemia intermedia")
_add(THAL_TRAIT, "thalassemia trait", "thalassaemia trait", "thalassemia minor",
     "thalassaemia minor", "thal trait", "beta thalassemia trait", "beta thalassaemia trait")
_add(THAL_UNSPECIFIED, "thalassemia", "thalassaemia")
_add(HAEMOCHROMATOSIS, "haemochromatosis", "hemochromatosis", "iron overload")
_add(CELIAC, "celiac", "coeliac", "celiac disease", "coeliac disease")
_add(GLUTEN_SENSITIVITY, "gluten intolerance", "gluten sensitivity", "gluten allergy")
_add(IBS, "ibs", "irritable bowel", "irritable bowel syndrome")
_add(IBD, "ibd", "crohn", "crohns", "crohn disease", "ulcerative colitis", "inflammatory bowel disease")
_add(MALABSORPTION, "malabsorption", "chronic diarrhoea", "chronic diarrhea", "diarrhoea",
     "diarrhea", "short bowel")
_add(GOUT, "gout", "high uric acid", "uric acid", "hyperuricemia", "hyperuricaemia")
_add(OSTEOPOROSIS, "osteoporosis", "osteopenia", "weak bones")
_add(VITAMIN_D_DEFICIENCY, "vitamin d deficiency", "vit d deficiency", "low vitamin d",
     "vitamin d deficient")
_add(B12_DEFICIENCY, "vitamin b12 deficiency", "b12 deficiency", "low b12", "low vitamin b12")
_add(OBESITY, "obesity", "obese", "morbid obesity", "morbidly obese")
_add(OVERWEIGHT, "overweight")
_add(UNDERWEIGHT, "underweight", "malnutrition", "malnourished", "low weight")
_add(EATING_DISORDER, "eating disorder", "anorexia", "anorexia nervosa", "bulimia",
     "bulimia nervosa", "binge eating", "binge eating disorder", "arfid")
_add(GERD, "gerd", "acid reflux", "acidity", "reflux", "heartburn")
_add(TUBERCULOSIS, "tuberculosis", "tb")

# Longest phrase first, so the most specific reading claims the words.
_PHRASES = sorted(_VOCABULARY, key=len, reverse=True)
_PATTERNS = [
    (phrase, re.compile(rf"(?<![a-z0-9ऀ-ॿ]){re.escape(phrase)}(?![a-z0-9ऀ-ॿ])"))
    for phrase in _PHRASES
]

_CKD_STAGE = re.compile(
    r"(?:stage|ckd|g)\s*(1|2|3a|3b|3|4|5|iiia|iiib|iii|iv|v|ii|i)(?![a-z0-9])"
)
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iiia": "3a", "iiib": "3b", "iv": "4", "v": "5"}


def normalise(text: str) -> str:
    """Lowercase, turn punctuation into spaces, collapse whitespace."""
    lowered = text.lower().replace("’", "'").replace("'s", "s")
    return re.sub(r"\s+", " ", re.sub(r"[^\wऀ-ॿ]+", " ", lowered)).strip()


def ckd_stage_from_egfr(egfr: float | None) -> str | None:
    """KDIGO 2012 GFR categories."""
    if egfr is None:
        return None
    if egfr >= 90:
        return "1"
    if egfr >= 60:
        return "2"
    if egfr >= 45:
        return "3a"
    if egfr >= 30:
        return "3b"
    if egfr >= 15:
        return "4"
    return "5"


@dataclass(frozen=True)
class ConditionProfile:
    codes: frozenset[str] = frozenset()
    #: KDIGO G-stage when known ("1", "2", "3", "3a", "3b", "4", "5").
    ckd_stage: str | None = None
    #: Entries that matched no known condition, kept so they can be reported.
    unrecognised: tuple[str, ...] = ()
    raw: tuple[str, ...] = field(default_factory=tuple)

    def has(self, *codes: str) -> bool:
        return any(code in self.codes for code in codes)

    def has_any(self, group) -> bool:
        return not self.codes.isdisjoint(group)

    @property
    def on_dialysis(self) -> bool:
        return DIALYSIS in self.codes

    @property
    def ckd_stage_number(self) -> float | None:
        """Stage as a number for comparisons (3a -> 3.0, 3b -> 3.5)."""
        if self.ckd_stage is None:
            return 5.0 if self.on_dialysis else None
        return {"3a": 3.0, "3b": 3.5}.get(self.ckd_stage, float(self.ckd_stage[0]))

    @property
    def advanced_ckd(self) -> bool:
        """Stage 4-5 or dialysis: where potassium/phosphorus/fluid limits are routine."""
        stage = self.ckd_stage_number
        return self.on_dialysis or (stage is not None and stage >= 4)

    def labels(self) -> list[str]:
        return [LABELS.get(code, code) for code in sorted(self.codes)]


def parse_conditions(entries, egfr: float | None = None) -> ConditionProfile:
    """Parse free-text conditions into canonical codes."""
    codes: set[str] = set()
    unrecognised: list[str] = []
    stage: str | None = None
    raw = tuple(str(e) for e in (entries or []) if str(e).strip())

    for entry in raw:
        text = normalise(entry)
        if not text:
            continue
        taken = [False] * len(text)
        matched_here: set[str] = set()
        for phrase, pattern in _PATTERNS:
            for match in pattern.finditer(text):
                start, end = match.span()
                if any(taken[start:end]):
                    continue
                for i in range(start, end):
                    taken[i] = True
                matched_here.update(_VOCABULARY[phrase])
        if matched_here & {CKD, DIALYSIS} or "kidney" in text or "renal" in text:
            found = _CKD_STAGE.search(text)
            if found:
                stage = _ROMAN.get(found.group(1), found.group(1))
        if matched_here:
            codes |= matched_here
        else:
            unrecognised.append(entry.strip())

    egfr_stage = ckd_stage_from_egfr(egfr)
    if egfr_stage is not None:
        # A measured eGFR is better evidence than a remembered stage, but it
        # only implies kidney disease below 60 (or with other markers we don't
        # collect), so a normal eGFR does not add the code.
        stage = egfr_stage if (CKD in codes or egfr < 60) else stage
        if egfr < 60:
            codes.add(CKD)

    # A specific diabetes type makes the generic reading redundant.
    if codes & {T2DM, T1DM, GDM}:
        codes.discard(DIABETES_UNSPECIFIED)
    if codes & {THAL_MAJOR, THAL_TRAIT}:
        codes.discard(THAL_UNSPECIFIED)
    if DIALYSIS in codes:
        codes.add(CKD)

    return ConditionProfile(
        codes=frozenset(codes), ckd_stage=stage, unrecognised=tuple(unrecognised), raw=raw
    )
