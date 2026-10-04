"""
services/answer_guard.py

Checks a model's chat answer before the user sees it (or, when streamed,
before it is stored and finalised).

Three things are removed, sentence by sentence:

* instructions to start, stop, skip or change the dose or timing of a
  medicine -- the system prompt forbids them, and a prompt is not a control;
* recommendations of a food on the user's never-serve list (allergies, diet,
  fasting, medical rules). A sentence that names the food in order to warn
  against it ("avoid peanuts", "no maida") is kept;
* claims that food will cure or reverse a disease, or guarantees of a result
  (docs/REGULATORY.md, section 4). "There is no guaranteed cure" is kept.

When anything is removed, a short note says so, so the reader knows the
answer was edited and why.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_SENTENCE_IN_LINE = re.compile(r"(?<=[.!?।])\s+")

_MEDICINE_WORDS = (
    r"insulin|metformin|glimepiride|gliclazide|glibenclamide|sulfonylurea|dapagliflozin|"
    r"empagliflozin|thyroxine|levothyroxine|thyronorm|eltroxin|warfarin|acitrom|statin|"
    r"atorvastatin|rosuvastatin|telmisartan|amlodipine|ramipril|losartan|medicine|medication|"
    r"tablet|tablets|dose|dosage|pill|pills|dawai|dawa"
)
_DOSE_CHANGE = re.compile(
    rf"\b(stop|stopping|skip|skipping|reduce|reducing|increase|increasing|double|halve|cut down|"
    rf"cut back|taper|discontinue|quit|start|starting|switch|replace|lower|raise|adjust|omit)\b"
    rf"[^.!?\n]{{0,60}}\b({_MEDICINE_WORDS})\b"
    rf"|\b({_MEDICINE_WORDS})\b[^.!?\n]{{0,40}}\b(stop|skip|reduce|increase|double|halve|lower|raise|"
    rf"adjust|discontinue|omit)\b"
    rf"|\b(half|double|extra)\b[^.!?\n]{{0,30}}\b({_MEDICINE_WORDS})\b"
    rf"|\b\d+(\.\d+)?\s?(units?|iu)\b[^.!?\n]{{0,30}}\binsulin\b"
    rf"|\binsulin\b[^.!?\n]{{0,30}}\b\d+(\.\d+)?\s?(units?|iu)\b",
    re.IGNORECASE,
)
_ASK_DOCTOR = re.compile(r"\b(doctor|physician|clinician|endocrinologist|diabetologist|nephrologist)\b",
                         re.IGNORECASE)
_NEGATION = re.compile(
    r"\b(avoid|avoiding|don't|do not|dont|never|skip|without|instead of|not|no|allergic|allergy|"
    r"exclude|excluded|cut out|limit|steer clear|free from|free|replace|swap out)\b",
    re.IGNORECASE,
)

_CONDITIONS = (
    r"diabetes|diabetic|prediabetes|pcos|pcod|thyroid|hypothyroidism|hypertension|blood pressure|bp|"
    r"fatty liver|nafld|kidney disease|ckd|cholesterol|heart disease|obesity|insulin resistance|"
    r"anaemia|anemia|cancer|arthritis"
)
# Verbs of cure only: "eliminate added sugar" and "reduce your BP" are advice.
_CLAIM = re.compile(
    rf"\b(cure[sd]?|curing|reverse[sd]?|reversal|reversing|undo)\b"
    rf"[^.!?\n]{{0,40}}\b({_CONDITIONS})\b"
    rf"|\b({_CONDITIONS})\b[^.!?\n]{{0,30}}\b(reversal|can be (cured|reversed)|is curable)\b"
    rf"|\bguarantee[sd]?\b|\b100\s?% (results?|success|effective)\b",
    re.IGNORECASE,
)
_CLAIM_NEGATION = re.compile(r"\b(no|not|cannot|can't|isn't|never|nothing|false|myth)\b", re.IGNORECASE)

MEDICINE_NOTE = (
    "I removed advice about changing a medicine or its dose: only your doctor can decide that."
)
FOOD_NOTE = "I removed a suggestion that included something you avoid ({items})."
CLAIM_NOTE = ("I removed a claim that food can cure or reverse a condition: diet supports your care, "
              "it does not replace it.")


@dataclass
class GuardResult:
    text: str
    removed_medicine: int = 0
    removed_foods: list[str] = field(default_factory=list)
    removed_claims: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.removed_medicine or self.removed_foods or self.removed_claims)


def guard_answer(text: str, exclusions=None) -> GuardResult:
    if not text:
        return GuardResult(text or "")
    removed_medicine = 0
    removed_claims = 0
    removed_foods: list[str] = []
    out_lines: list[str] = []
    # Line by line, so markdown structure (lists, blank lines) survives, and
    # sentence by sentence within a line.
    for line in text.split("\n"):
        if not line.strip():
            out_lines.append(line)
            continue
        sentences = _SENTENCE_IN_LINE.split(line)
        kept = []
        for sentence in sentences:
            stripped = sentence.strip()
            if not stripped:
                continue
            # "Ask your doctor before you reduce your insulin" is the advice we
            # want; only instructions that are not deferred to a clinician go.
            if _DOSE_CHANGE.search(stripped) and not _ASK_DOCTOR.search(stripped):
                removed_medicine += 1
                continue
            if _CLAIM.search(stripped) and not _CLAIM_NEGATION.search(stripped):
                removed_claims += 1
                continue
            if exclusions is not None:
                violation = exclusions.first_violation(stripped)
                if violation and not _NEGATION.search(stripped):
                    removed_foods.append(violation.term)
                    continue
            kept.append(sentence)
        if len(kept) == len([x for x in sentences if x.strip()]):
            out_lines.append(line)
        elif kept:
            indent = line[: len(line) - len(line.lstrip())]
            out_lines.append(indent + " ".join(k.strip() for k in kept))

    if not removed_medicine and not removed_foods and not removed_claims:
        return GuardResult(text)

    result = "\n".join(out_lines).strip()
    notes = []
    if removed_medicine:
        notes.append(MEDICINE_NOTE)
    if removed_foods:
        notes.append(FOOD_NOTE.format(items=", ".join(dict.fromkeys(removed_foods))))
    if removed_claims:
        notes.append(CLAIM_NOTE)
    result = (result + "\n\n_" + " ".join(notes) + "_").strip()
    return GuardResult(result, removed_medicine, removed_foods, removed_claims)
