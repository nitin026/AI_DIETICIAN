"""
Phase 5.10: no cure, reversal or guarantee claims -- in model answers, in
the interface, in messaging templates or in demo content
(docs/REGULATORY.md, section 4).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend.services.answer_guard import CLAIM_NOTE, guard_answer
from backend.services.demo_persona_service import PERSONAS
from backend.services.messaging import TEMPLATES

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("claim", [
    "This plan will reverse your diabetes in 90 days.",
    "Methi water cures diabetes naturally.",
    "Following this diet, PCOS can be reversed completely.",
    "We guarantee you will lose 5 kg this month.",
    "Our programme gives 100% results for thyroid.",
    "Start your type 2 diabetes reversal journey today.",
])
def test_claims_are_removed(claim):
    result = guard_answer(f"Eat more vegetables. {claim} Drink water as advised.")
    assert result.removed_claims == 1
    assert claim not in result.text
    assert "Eat more vegetables." in result.text and CLAIM_NOTE in result.text


@pytest.mark.parametrize("fine", [
    "There is no guaranteed cure for diabetes, but food choices help your sugar control.",
    "Diet cannot reverse kidney disease, so follow your nephrologist's advice.",
    "Eliminate added sugar from your tea.",
    "Reducing salt can help lower your blood pressure.",
    "Some people reach remission of type 2 diabetes with weight loss under medical supervision.",
    "Reverse the order: eat the salad before the rice.",
])
def test_ordinary_advice_is_kept(fine):
    result = guard_answer(fine)
    assert result.removed_claims == 0 and result.text == fine


# Claim words as they would appear in copy. `.reverse(` (the JS array method)
# and "cured meats" are not claims.
_COPY_CLAIM = re.compile(
    r"\b(reversal|reversing|revers(e|es|ed) (your|the|type|t2d|diabetes|pcos)|cures?\b(?! (meat|fish))|"
    r"guarantee[sd]?|clinically proven|100% results?)",
    re.IGNORECASE,
)


def _strings_in_js(source: str) -> list[str]:
    return re.findall(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`([^`]*)`", source)


def test_interface_copy_makes_no_claims():
    offending = []
    for path in list((ROOT / "frontend" / "src").rglob("*.js")) + list((ROOT / "frontend").glob("*.html")):
        if path.name.endswith(".test.mjs"):
            continue
        text = path.read_text(encoding="utf-8")
        chunks = ["".join(groups) for groups in _strings_in_js(text)] if path.suffix == ".js" else [text]
        for chunk in chunks:
            for match in _COPY_CLAIM.finditer(chunk):
                offending.append(f"{path.relative_to(ROOT)}: ...{chunk[max(0, match.start() - 30):match.end() + 30]}...")
    assert not offending, "\n".join(offending)


def test_messages_and_demo_content_make_no_claims():
    texts = [t["text"] for t in TEMPLATES.values()]
    for persona in PERSONAS.values():
        texts += [str(persona.get(k, "")) for k in ("title", "tagline", "bio", "headline")]
    joined = json.dumps(texts, ensure_ascii=False)
    assert not _COPY_CLAIM.search(joined), _COPY_CLAIM.search(joined)
