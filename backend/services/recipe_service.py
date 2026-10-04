"""
services/recipe_service.py
==========================

Cooking steps for one dish, generated when a reader opens it.

Meal plans previously carried a `recipe_steps` field filled with a placeholder:
`["Prepare the listed ingredients and cook to taste."]` on the compact LLM path,
and three lines of generic advice ("Use minimal oil and salt", "Cook ingredients
fresh...") on the deterministic fallback. Neither is a recipe. A field labelled
"recipe" that contains advice applicable to every dish ever cooked is worse than
an empty field, because an empty field prompts the reader to look elsewhere and
a filled one does not.

Real steps are generated one dish at a time, on request, for a reason that is
arithmetic rather than aesthetic: a week is 35 dishes, and asking for steps up
front would cost more tokens than the entire rest of the plan, against a free
tier of 8,000 tokens per minute that already forces days to fall back to the
template. One dish is affordable. Thirty-five are not.
"""
from __future__ import annotations

from loguru import logger

from backend.services import llm_service

RECIPE_SYSTEM = (
    "You are an experienced Indian home cook writing instructions for one dish. "
    "Write only the steps, as a numbered list. Be specific about heat, order and "
    "timing. Use the given ingredients and quantities and add nothing else. "
    "Do not restate the ingredient list, do not add nutrition commentary, and do "
    "not add health advice."
)

#: Beyond this the model is padding rather than instructing.
MAX_STEPS = 10


def build_recipe_prompt(
    dish_name: str,
    ingredients: list[str],
    portions_g: dict[str, float],
    cooking_skill: str,
    regional_cuisine: str,
) -> str:
    """
    Ask for this dish specifically, with the portions the planner solved for.

    Passing the grams matters: the planner computed them from the energy
    allocation, so a recipe written against different quantities would not
    produce the meal whose macros are shown next to it.
    """
    if portions_g:
        lines = [f"- {name}: {grams:g} g" for name, grams in portions_g.items()]
    else:
        lines = [f"- {item}" for item in ingredients]

    detail = {
        "beginner": (
            "The cook is a beginner. Name the utensil, say what each stage should "
            "look like, and do not assume any technique is obvious."
        ),
        "advanced": "The cook is experienced. Be brief and skip basic technique.",
    }.get(cooking_skill, "The cook is reasonably confident in the kitchen.")

    return (
        f"Write the cooking steps for: {dish_name}\n\n"
        f"Ingredients and quantities for one serving:\n" + "\n".join(lines) + "\n\n"
        f"Cuisine style: {regional_cuisine.replace('_', ' ')}. {detail}\n"
        f"Give at most {MAX_STEPS} steps. Return only the numbered steps."
    )


def parse_steps(raw: str) -> list[str]:
    """
    Turn the model's prose into a list of steps.

    Numbering, bullets and stray blank lines are stripped; the text is not
    otherwise rewritten. Anything that survives is what the model actually
    said, which is the only thing that should end up in a field called
    `recipe_steps`.
    """
    steps: list[str] = []
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line:
            continue
        # "1.", "1)", "-", "*", "Step 1:" -- all just list decoration.
        for prefix in ("Step ", "step "):
            if line.startswith(prefix):
                line = line[len(prefix):]
        line = line.lstrip("0123456789").lstrip(".):-*").strip()
        if line:
            steps.append(line)
    return steps[:MAX_STEPS]


async def generate_recipe_steps(
    dish_name: str,
    ingredients: list[str],
    portions_g: dict[str, float] | None = None,
    cooking_skill: str = "intermediate",
    regional_cuisine: str = "pan_indian",
    exclusions=None,
) -> dict:
    """
    Steps for one dish, or an honest statement that none could be generated.

    Never returns filler. If the model is unreachable the caller gets
    `available: false` and a reason, which the UI can show alongside the
    recipe-video link the plan already carries.

    `exclusions` (the user's ExclusionSet) is checked three times: the dish
    and its ingredients before anything is generated, the prompt names what
    must not be added (the model used to be free to suggest a cashew garnish
    to a nut-allergic user), and the generated steps are screened before
    they are returned.
    """
    if exclusions is not None:
        violation = exclusions.first_violation(dish_name, ingredients)
        if violation:
            return {
                "dish_name": dish_name,
                "steps": [],
                "available": False,
                "reason": f"This dish contains {violation.term} ({violation.reason}), which you avoid.",
            }
    prompt = build_recipe_prompt(
        dish_name, ingredients, portions_g or {}, cooking_skill, regional_cuisine
    )
    if exclusions is not None and exclusions.terms:
        avoid = sorted({rule[2] for rule in exclusions.rules if rule[3] in ("allergy", "diet", "fasting", "condition")})
        if avoid:
            prompt += (
                "\nThe person must not eat: " + ", ".join(avoid)
                + ". Do not add, garnish with or suggest any of these."
            )
    try:
        raw = await llm_service.generate(prompt, system=RECIPE_SYSTEM, task="chat")
    except Exception as exc:
        logger.warning("Recipe generation failed for '{}': {}", dish_name, exc)
        return {
            "dish_name": dish_name,
            "steps": [],
            "available": False,
            "reason": (
                "Cooking steps could not be generated right now. The recipe "
                "video linked with this meal is unaffected."
            ),
        }

    steps = parse_steps(raw)
    if exclusions is not None:
        unsafe = [step for step in steps if exclusions.first_violation(step)]
        if unsafe:
            logger.warning("Recipe for '{}' added an excluded food; withheld.", dish_name)
            return {
                "dish_name": dish_name,
                "steps": [],
                "available": False,
                "reason": "The generated steps added an ingredient you avoid, so they were withheld.",
            }
    if not steps:
        return {
            "dish_name": dish_name,
            "steps": [],
            "available": False,
            "reason": "The model returned no usable steps for this dish.",
        }

    return {
        "dish_name": dish_name,
        "steps": steps,
        "available": True,
        "portions_used_g": portions_g or {},
    }
