"""
services/drug_nutrient.py
=========================

Food-drug interactions, keyed by drug CLASS and matched the way Indian
prescriptions are actually written: generic names, class suffixes (-pril,
-sartan, -gliflozin) and common Indian brands (Glycomet, Thyronorm, Acitrom,
Telma, Pan-D).

This replaces two tables that disagreed. nutrition_service had one (used for
the nutrient report) and health_warning_service had a smaller one (used by the
meal planner and chat). Neither knew ramipril, olmesartan, gliclazide,
phenelzine or Eltroxin; the "sulfonylurea" key matched no actual drug name;
and the grapefruit warning fired for rosuvastatin and pravastatin, which are
not CYP3A4 substrates, while missing felodipine, which is.

Each rule is information to discuss with the prescriber. None of them tells
anyone to change a dose.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from backend.services.conditions import normalise


@dataclass(frozen=True)
class DrugClass:
    code: str
    label: str
    #: Whole-word names: generics and Indian brands, normalised form.
    names: tuple[str, ...]
    #: Regexes over the normalised text, for class suffixes.
    patterns: tuple[str, ...]
    notes: tuple[str, ...]
    citation: str
    #: "caution" for hypoglycaemia or hyperkalaemia risk; "info" otherwise.
    severity: str = "info"


CLASSES: tuple[DrugClass, ...] = (
    DrugClass(
        "vitamin_k_antagonist", "Warfarin / acenocoumarol",
        ("warfarin", "warf", "acenocoumarol", "acitrom", "nicoumalone", "uniwarfin"),
        (),
        ("Keep vitamin K intake CONSISTENT from day to day (palak, methi, sarson, cabbage, "
         "broccoli). Sudden increases or decreases change your INR. Do not simply avoid "
         "these foods.",),
        "Holbrook AM et al., Arch Intern Med 2005;165:1095", "caution",
    ),
    DrugClass(
        "metformin", "Metformin",
        ("metformin", "glycomet", "glucophage", "gluformin", "obimet", "janumet", "galvus met",
         "gemer", "glycomet gp", "istamet", "zoryl m"),
        (),
        ("Long-term metformin lowers vitamin B12 absorption. Ask for a B12 test every 1-2 "
         "years, especially if you are vegetarian.",),
        "ADA Standards of Care 2024, section 9; Aroda VR et al., JCEM 2016;101:1754",
    ),
    DrugClass(
        "sulfonylurea", "Sulfonylurea (gliclazide, glimepiride, glibenclamide)",
        ("glimepiride", "gliclazide", "glibenclamide", "glyburide", "glipizide", "amaryl",
         "glimy", "diamicron", "reclide", "daonil", "glynase", "gemer", "glycomet gp",
         "zoryl", "zoryl m"),
        (r"\bglim\w*",),
        ("These medicines can cause low blood sugar if you skip or delay a meal, fast, or "
         "exercise much more than usual. Do not fast (vrat, roza) without your doctor "
         "adjusting the dose first.",),
        "RSSDI Clinical Practice Recommendations 2022; IDF-DAR Ramadan Guidelines 2021",
        "caution",
    ),
    DrugClass(
        "insulin", "Insulin",
        ("insulin", "lantus", "glargine", "basalog", "basaglar", "novorapid", "aspart", "lispro",
         "humalog", "huminsulin", "actrapid", "mixtard", "novomix", "tresiba", "degludec",
         "ryzodeg", "detemir", "levemir", "wosulin", "insugen", "glaritus"),
        (),
        ("Do not skip or delay meals after an insulin dose. Keep carbohydrate at each meal "
         "consistent from day to day, and carry glucose tablets or sugar. Insulin doses are "
         "set only by your doctor -- this app never advises on them.",),
        "ADA Standards of Care 2024, sections 6 and 9", "caution",
    ),
    DrugClass(
        "sglt2_inhibitor", "SGLT2 inhibitor (dapagliflozin, empagliflozin)",
        ("forxiga", "jardiance", "gibtulio", "remo", "remogliflozin", "dapa", "oxra"),
        (r"\b\w+gliflozin\b",),
        ("Drink enough water. Very low-carbohydrate diets and prolonged fasting raise the "
         "risk of ketoacidosis on these medicines -- check with your doctor before fasting "
         "or going keto.",),
        "FDA Drug Safety Communication 2015/2020; IDF-DAR Ramadan Guidelines 2021", "caution",
    ),
    DrugClass(
        "levothyroxine", "Levothyroxine",
        ("levothyroxine", "thyroxine", "thyronorm", "eltroxin", "thyrox", "lethyrox",
         "thyrofit", "thyroup", "t4"),
        (),
        ("Take it on an empty stomach with water, 30-60 minutes before breakfast (chai and "
         "coffee count as breakfast). Keep calcium, iron, soya and high-fibre supplements "
         "at least 4 hours away from the dose.",),
        "ATA Guidelines for Hypothyroidism, Thyroid 2014;24:1670",
    ),
    DrugClass(
        "ace_inhibitor", "ACE inhibitor",
        ("cardace", "envas", "lisoril", "coversyl"),
        (r"\b(?!april\b)\w+pril\b",),
        ("ACE inhibitors raise blood potassium. Avoid potassium-based salt substitutes "
         "(many 'low sodium' salts) and potassium supplements unless your doctor approves.",),
        "KDIGO 2021 BP guideline; Raebel MA, Cardiovasc Ther 2012;30:e156", "caution",
    ),
    DrugClass(
        "arb", "Angiotensin receptor blocker",
        ("telma", "telmikind", "telvas", "losar", "repace", "olmezest", "olsar", "olmy", "valzaar"),
        (r"\b\w+sartan\b",),
        ("ARBs raise blood potassium. Avoid potassium-based salt substitutes (many 'low "
         "sodium' salts) and potassium supplements unless your doctor approves.",),
        "KDIGO 2021 BP guideline; Raebel MA, Cardiovasc Ther 2012;30:e156", "caution",
    ),
    DrugClass(
        "potassium_sparing_diuretic", "Potassium-sparing diuretic",
        ("spironolactone", "aldactone", "eplerenone", "amiloride", "finerenone", "kerendia"),
        (),
        ("This medicine keeps potassium in the body. Avoid potassium supplements and "
         "potassium-based salt substitutes.",),
        "Raebel MA, Cardiovasc Ther 2012;30:e156", "caution",
    ),
    DrugClass(
        "potassium_wasting_diuretic", "Thiazide or loop diuretic",
        ("hydrochlorothiazide", "chlorthalidone", "indapamide", "furosemide", "frusemide",
         "torsemide", "lasix", "dytor", "natrilix", "hctz"),
        (),
        ("These diuretics can lower potassium and magnesium. Include potassium-rich foods "
         "(fruit, vegetables, dal, coconut water) unless you also have kidney disease, and "
         "report cramps or palpitations.",),
        "Ellison DH, Felker GM, NEJM 2017;377:1964",
    ),
    DrugClass(
        "statin_cyp3a4", "Atorvastatin / simvastatin / lovastatin",
        ("atorvastatin", "simvastatin", "lovastatin", "atorva", "lipvas", "storvas", "atocor",
         "tonact", "aztor", "simvotin"),
        (),
        ("Avoid large amounts of grapefruit or its juice: it raises the level of this "
         "statin in the blood. Report unexplained muscle pain.",),
        "Bailey DG et al., CMAJ 2013;185:309",
    ),
    DrugClass(
        "statin_other", "Rosuvastatin / pravastatin / pitavastatin",
        ("rosuvastatin", "pravastatin", "pitavastatin", "rosuvas", "rozavel", "crestor",
         "rozucor", "rosulip"),
        (),
        ("Grapefruit does not meaningfully affect this statin. Report unexplained muscle "
         "pain to your doctor.",),
        "Bailey DG et al., CMAJ 2013;185:309",
    ),
    DrugClass(
        "ccb_grapefruit", "Felodipine / nifedipine",
        ("felodipine", "nifedipine", "plendil", "depin", "nicardia", "calcigard"),
        (),
        ("Avoid grapefruit and its juice: it can raise the level of this blood-pressure "
         "medicine and cause dizziness or swelling.",),
        "Bailey DG et al., CMAJ 2013;185:309",
    ),
    DrugClass(
        "maoi", "MAO inhibitor (incl. linezolid)",
        ("phenelzine", "tranylcypromine", "isocarboxazid", "moclobemide", "selegiline",
         "rasagiline", "linezolid", "linospan", "lizolid"),
        (),
        ("Avoid foods high in tyramine: aged or matured cheese, fermented soya (soy sauce, "
         "miso), cured or fermented meats, yeast extracts, over-ripe or spoiled food, and "
         "tap beer. Fresh paneer and fresh curd are low in tyramine.",),
        "Gillman PK, J Clin Psychopharmacol 2018;38:246; Flockhart DA, J Clin Psychiatry 2012;73:17",
        "caution",
    ),
    DrugClass(
        "isoniazid", "Isoniazid (TB treatment)",
        ("isoniazid", "inh", "isonex", "akt", "akt 4", "rifinah", "forecox"),
        (),
        ("Isoniazid depletes vitamin B6; a B6 (pyridoxine) supplement is usually given with "
         "it. Avoid alcohol, and avoid tyramine- and histamine-rich foods (aged cheese, "
         "some fish such as tuna) if you get flushing or headache.",),
        "WHO TB Guidelines 2022; Index TB Guidelines (India) 2016",
    ),
    DrugClass(
        "ppi", "Proton pump inhibitor",
        ("omeprazole", "pantoprazole", "rabeprazole", "esomeprazole", "lansoprazole", "pan",
         "pan d", "pantocid", "razo", "rablet", "omez", "nexpro", "nexium", "pantop"),
        (r"\b\w+prazole\b",),
        ("Long-term use reduces absorption of vitamin B12 and magnesium. Ask about testing "
         "if you have taken it for more than a year.",),
        "Lam JR et al., JAMA 2013;310:2435; FDA Drug Safety Communication 2011",
    ),
    DrugClass(
        "quinolone_tetracycline", "Fluoroquinolone or tetracycline antibiotic",
        ("ciprofloxacin", "levofloxacin", "ofloxacin", "moxifloxacin", "norfloxacin",
         "doxycycline", "tetracycline", "minocycline", "ciplox", "levoflox", "zenflox",
         "doxy"),
        (),
        ("Take it at least 2 hours before or 6 hours after milk, curd, paneer, calcium, iron "
         "or antacids -- they bind the antibiotic and stop it working.",),
        "Product labelling (ciprofloxacin, doxycycline); Neuvonen PJ, Drugs 1976;11:45",
    ),
    DrugClass(
        "bisphosphonate", "Bisphosphonate",
        ("alendronate", "risedronate", "ibandronate", "osteofos"),
        (),
        ("Take it first thing in the morning with plain water only, then wait at least 30 "
         "minutes before food, chai or other medicines, and stay upright.",),
        "Product labelling (alendronate)",
    ),
    DrugClass(
        "corticosteroid", "Oral corticosteroid",
        ("prednisolone", "prednisone", "methylprednisolone", "dexamethasone", "deflazacort",
         "wysolone", "omnacortil", "medrol", "defcort"),
        (),
        ("Steroids raise blood sugar and reduce calcium absorption. Keep sweets low, keep "
         "calcium and vitamin D adequate, and tell your doctor if you have diabetes.",),
        "ACR Glucocorticoid-Induced Osteoporosis Guideline 2022",
    ),
    DrugClass(
        "anticonvulsant", "Enzyme-inducing anticonvulsant",
        ("phenytoin", "eptoin", "carbamazepine", "tegretol", "phenobarbitone", "phenobarbital",
         "valproate", "valparin", "oxcarbazepine"),
        (),
        ("Long-term use lowers vitamin D and folate. Ask about vitamin D testing; do not "
         "start folic acid supplements without your doctor, as they can change drug levels.",),
        "Pack AM, Neurology 2004;62:S24",
    ),
    DrugClass(
        "lithium", "Lithium",
        ("lithium", "lithosun", "licab"),
        (),
        ("Keep salt and fluid intake steady from day to day. A sudden low-salt diet, "
         "dehydration or heavy sweating can raise lithium to toxic levels.",),
        "NICE CG185; product labelling",
        "caution",
    ),
)

_COMPILED = [
    (
        cls,
        [re.compile(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])") for name in cls.names]
        + [re.compile(p) for p in cls.patterns],
    )
    for cls in CLASSES
]


def drug_classes(medications) -> dict[str, list[str]]:
    """Map each matched class code to the medication entries that matched it."""
    found: dict[str, list[str]] = {}
    for entry in medications or []:
        text = normalise(str(entry))
        if not text:
            continue
        for cls, patterns in _COMPILED:
            if any(p.search(text) for p in patterns):
                found.setdefault(cls.code, []).append(str(entry).strip())
    return found


def interactions(medications) -> list[dict]:
    """Structured interaction notes for the given medication list."""
    matched = drug_classes(medications)
    by_code = {cls.code: cls for cls in CLASSES}
    result = []
    for code, entries in matched.items():
        cls = by_code[code]
        for note in cls.notes:
            result.append({
                "class": code,
                "label": cls.label,
                "medications": entries,
                "note": note,
                "severity": cls.severity,
                "citation": cls.citation,
            })
    return result


def interaction_notes(medications) -> list[str]:
    """Plain-text notes, for callers that show a list of strings."""
    return [item["note"] for item in interactions(medications)]


def has_class(medications, *codes: str) -> bool:
    matched = drug_classes(medications)
    return any(code in matched for code in codes)


#: Medicines that cause hypoglycaemia when a meal is skipped or a fast is kept.
HYPOGLYCAEMIA_RISK = ("insulin", "sulfonylurea")
