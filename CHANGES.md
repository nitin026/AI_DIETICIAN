# What changed and why

Four things were asked for: derive micronutrients from published methods instead
of returning constants, add English/Hindi voice input everywhere people type,
turn the chatbot into a voice bot, and make the interface work for Indian users.
This document covers all four, plus three bugs found while reading the code.

---

## 1. Micronutrients are now derived, not looked up

### What was there before

`backend/services/nutrient_reference.py` held `BASE_MICRONUTRIENT_TARGETS`: 33
flat constants returned to every user. `build_micronutrient_targets()` applied
exactly two adjustments — iron by sex, calcium and vitamin D above age 60 — plus
a handful of disease overrides.

A 45 kg sedentary woman and a 95 kg manual labourer received the same magnesium
target, the same vitamin A target, and the same B-vitamin targets, despite
needing roughly twice the energy apart.

The constants were also internally inconsistent. Vitamin A 840 µg is the ICMR-NIN
2020 **female** RDA; iron 19 mg is the **male** one. Vitamin C 80 mg is the 2020
male figure while B9 220 µg is the female figure. The table was assembled from
mixed sources and mixed sexes.

### What replaces it

A new module, `backend/services/micronutrient_models.py`, derives each nutrient
from the person's age, sex, body weight, height, computed energy requirement,
protein and fat intake, diet type, life stage, diseases, medications and smoking
status. `nutrient_reference.py` is now a thin compatibility layer over it, so
existing imports keep working.

Five derivation methods are used, chosen per nutrient by what the literature
actually supports:

| Method | Nutrients | Basis |
|---|---|---|
| **Energy-scaled** | B1, B2, B3, vitamin C, fibre, omega-3, omega-6 | Requirement rises with metabolic throughput |
| **Weight-scaled** | Vitamin A, magnesium, choline, vitamin K, copper, selenium, water | Requirement tracks body size / lean mass |
| **Nutrient-coupled** | B6, vitamin E, chloride, phosphorus | Requirement tracks another intake |
| **Factorial** | Iron, zinc, calcium | Losses ÷ absorption |
| **Fixed with modifiers** | B9, B12, iodine, vitamin D, sodium, potassium | No dose-response scaling exists; life stage and disease still apply |

### The anchoring decision

Rather than importing US IOM values, I anchored on **ICMR-NIN 2020**, because it
is the Indian standard and it models Indian dietary bioavailability — which
matters enormously for iron and zinc in a cereal-and-pulse diet.

ICMR-NIN publishes its own scaling mechanisms, which made this possible:

- **Thiamin** 0.6 mg/1000 kcal (men), 0.8 (women) — stated in the report
- **Riboflavin** 0.9 mg/1000 kcal (men), 1.1 (women) — stated
- **Fibre** 30 g/2000 kcal — stated as a density
- **Niacin** back-calculates to 6.6 mg NE/1000 kcal, exactly the FAO/WHO figure
- **Vitamin A** 1000/65 kg = 840/55 kg = 15.3 µg/kg — precisely weight-proportional
- **Magnesium** 440/65 = 370/55 = 6.75 mg/kg — precisely weight-proportional

So the reference Indian man (65 kg, 2710 kcal) and woman (55 kg, 2130 kcal)
reproduce the published RDA exactly, and everyone else scales from that anchor by
the mechanism ICMR itself documents.

### Worked example — iron

```
requirement_mg = (basal_loss + menstrual_loss + growth) / absorption_fraction

basal_loss     = 0.014 mg/kg/day          (Green et al. 1968; adopted by FAO/WHO)
menstrual_loss = 0.56 mg/day, 95th centile (Hallberg; women 15–50)
absorption     = 8%  ICMR baseline Indian mixed diet
                 10% non-vegetarian (haem iron present)
                 6%  vegan (no haem, highest phytate load)
```

A 65 kg vegetarian man: (0.91 + 0) / 0.08 = 11.4 mg… which is below the published
19 mg. The gap is the RDA:EAR ratio — ICMR publishes the EAR from the factorial
model, then applies a CV uplift for the RDA. That uplift is applied explicitly and
the reference man lands on 19 mg exactly.

A 52 kg vegan woman with anaemia: basal 0.73 + menstrual 0.56 = 1.29 mg, ÷ 0.06 =
21.5 mg, uplifted and then floored at the clinical anaemia minimum → **38 mg**.
The old code would have given her 29 mg, the flat female constant.

### Worked example — chloride

The old value was a flat 2300 mg, which meant a hypertensive user on a 1500 mg
sodium restriction still got 2300 mg of chloride — chemically incoherent, since
dietary chloride comes almost entirely from salt.

Chloride is now equimolar to sodium, per both IOM 2005 and EFSA 2019:

```
chloride_mg = sodium_mg x (35.453 / 22.990)
```

Restrict sodium and chloride follows. The test suite asserts this.

### Nutrients removed, and why

You asked for removal where no derivation method exists. Seven were removed:

| Removed | Reason |
|---|---|
| Chromium | IOM could not set an EAR; the AI is **median observed intake** from US surveys. No dose-response, no Indian data. |
| Manganese | Same — AI from observed intake. Deficiency is essentially unknown in free-living humans. |
| Molybdenum | Balance studies exist but in four subjects; no scaling variable was established. |
| Biotin (B7) | AI extrapolated from infant breast-milk content. No adult requirement study. |
| Pantothenic acid (B5) | AI from observed intake; deficiency only ever produced experimentally. |
| Glycemic index | A property of a **food**, not a daily human requirement. Category error to express as a target. |
| Glycemic load | Same. Meaningful for a meal, not derivable from a person's specifications. |

For the five micronutrients, the IOM states plainly that an EAR could not be
established and the Adequate Intake was set from what people happened to be
eating. Personalising a number that was never a requirement in the first place
would be fabrication, not science.

They are not silently dropped. `/predict-nutrients` returns a `removed_nutrients`
array with the reason and citation for each, and the UI renders them in a
collapsed panel. The omission is auditable.

Glycemic index and load are replaced by a `carbohydrate_quality` object holding
guidance that *is* actionable — whole grain proportion, pulse pairing, and the
sequencing advice that matters for post-prandial glucose.

### Provenance on every number

Each target carries a derivation record: method, the literal formula, the input
values used, every modifier applied with its reason, a plain-language rationale,
and a citation. The UI exposes this behind a "why this number?" control on each
nutrient card, and the API returns it under `derivations`.

This is the part that makes the feature defensible. A user — or a dietitian
reviewing the output — can see that their 38 mg iron target came from a specific
absorption assumption, and disagree with it if they have reason to.

### Verification

`tests/test_micronutrient_derivations.py` — 53 tests, all passing.

The anchor test asserts that reference adults receive the **published** ICMR-NIN
2020 RDA. 13 of 15 nutrients match exactly; iron carries 5% tolerance because the
published EAR is rounded before the RDA ratio is applied, and selenium is excluded
because ICMR quotes a flat adequate intake where we apply FAO/WHO weight scaling.

Other tests assert the properties that matter: energy-scaled nutrients rise with
energy, weight-scaled nutrients scale linearly with body weight, vegan > vegetarian
> non-vegetarian for iron and zinc, sodium restriction propagates to chloride,
pregnancy raises folate and iodine, obesity raises vitamin D, and — the regression
guard — that at least 18 nutrients differ across three dissimilar people. If
anyone reintroduces constants, that test fails.

One test deserves specific mention. `test_warfarin_adds_consistency_warning_not_avoidance`
asserts the vitamin K advice says *consistent intake*, not *avoid vitamin K*.
Telling a patient on a vitamin K antagonist to avoid leafy greens destabilises
their INR and is genuinely dangerous. The original code had the right instinct;
the test locks it in.

---

## 2. Voice input on every field people type into

`frontend/src/voice-input.js` is a reusable module. `attachVoiceInput(element)`
puts a microphone on any text input or textarea.

Applied to: likes, dislikes, allergies, pantry ingredients, regional cuisine,
occupation, other conditions, and medications.

**Two-tier recognition.** Web Speech API where available (Chrome, Edge, Android
Chrome). Where it isn't — notably Firefox and some Android WebViews — it records
audio and posts to your existing `/api/voice/transcribe` endpoint, which was
already in the codebase and unused by the frontend.

**Language handling.** A picker sets `en-IN` or `hi-IN` and persists the choice.
`en-IN` is used rather than `en-US` because Indian-accented English is recognised
substantially better by the India-tuned model.

**Spoken lists become real lists.** Dictating "paneer, aloo aur rajma" produces
three separate items. The parser splits on Hindi conjunctions (`aur`, `और`),
English `and`, and spoken punctuation, so users don't have to say "comma" aloud.
Hindi digits are normalised to Latin so quantities work.

Interim results stream into the field as you speak, so it's obvious the mic is
live. `prefers-reduced-motion` suppresses the pulse animation.

---

## 3. The chatbot is now a voice bot

`frontend/src/steps/step6-chat.js` gains a hands-free conversational mode.

- **Continuous loop.** Speak, get a spoken reply, mic reopens automatically. No tapping between turns.
- **Barge-in.** Talking over the bot stops its speech immediately, as a real conversation allows.
- **Silence detection** ends your turn without a button press.
- **Voice selection** prefers an Indian voice for the chosen language, so Hindi replies aren't read in an American accent.
- **Text stays available.** Voice is an addition, not a replacement — a mode toggle switches between them, and the transcript is visible either way.

Streaming replies are spoken sentence-by-sentence as they arrive rather than
buffered to completion, which removes the long pause users otherwise sit through.

---

## 4. Interface changes for Indian users

**Light theme by default.** The previous theme was dark-only with 6% white
borders. On a mid-range Android screen in daylight — which is where this will
actually be used — that is close to unreadable. Dark mode remains one tap away.

**A real mobile layout.** The old fixed 260px sidebar left roughly 100px of
content width on a 360px phone. It's now an off-canvas drawer with a scrim.

**Hindi interface.** `frontend/src/i18n.js` holds full Hindi translations, toggled
from the header without a reload. Noto Sans Devanagari is loaded explicitly,
because the system fallback renders conjuncts poorly on Android and Windows, and
line-height increases for Hindi, which needs more vertical room than Latin text.

**Asian-Indian BMI cut-offs.** Healthy is 18.5–23, not 18.5–25. Cardiometabolic
risk rises at a lower BMI in South Asians, and the international cut-off tells a
24-BMI Indian user they're fine when they are not. The UI states which standard
it's using rather than silently applying it.

**Height in feet and inches** shown alongside centimetres, because most users
know their height in feet.

**Condition list reordered** by prevalence in Indian primary care — type-2
diabetes, hypertension, hypothyroidism, anaemia, vitamin D deficiency and PCOS
first, since those cover the large majority of users.

**Touch targets at 44px minimum** and 16px input font, which stops iOS Safari
zooming on focus.

---

## Bugs found and fixed

**Addictions never reached the backend.** The frontend posted `smoking`,
`alcohol` and `tobacco` at the top level. `HealthProfile` expected them nested
under `addictions`. Pydantic dropped them silently, so the smoker vitamin C
adjustment was dead code for every user since it was written. The model now
accepts both shapes; there's a regression test.

**The adequacy chart plotted nothing.** `score_nutrient_adequacy` returns
`{overall_score, nutrients: {...}}`, but step 3 and step 8 both iterated the
wrapper object. The radar chart was plotting the literal strings "overall_score"
and "nutrients" with a score of 0. Both now read `.nutrients` and pull `.score`.
The insights chart also now sorts worst-first — a compliance chart exists to
surface gaps, not to display the nutrients that are already fine.

**The LLM could overwrite computed targets.** `_merge_daily_targets` in
`clinical_analyst.py` copied every key the model returned over the deterministic
values, so a hallucinated iron figure would silently replace a correctly derived
one. The LLM now writes prose only — explanations, food suggestions, warnings —
and numeric targets are immutable after derivation. This is the single most
important safety change in the diff.

Two smaller ones: `fiber_g` was assigned twice in the same dict literal in
`nutrition_service.py`, and `nutrient_intake` was declared twice in
`AnalyticsRequest`.

---

## Sources

**ICMR-NIN (2020).** *Nutrient Requirements for Indians: RDA and EAR.* National
Institute of Nutrition, Hyderabad. Primary anchor for all Indian RDA values,
bioavailability assumptions and energy-density coefficients.

**FAO/WHO (2004).** *Vitamin and Mineral Requirements in Human Nutrition,* 2nd ed.
Iron and zinc factorial models, niacin energy coefficient.

**IOM/NASEM DRI series (1997–2011).** Calcium and vitamin D (2011), B vitamins and
choline (1998), vitamin C and E (2000), micronutrients (2001), electrolytes (2005).
Source for the B6:protein and vitamin E:PUFA couplings, the smoker vitamin C
increment, and the explicit statements that no EAR could be set for the five
removed micronutrients.

**EFSA (2019).** Chloride and sodium dietary reference values.

**Green R et al. (1968).** Body iron excretion in man. *Am J Med* 45:336–53.
Source of the 0.014 mg/kg/day basal iron loss.

**Hallberg L, Rossander-Hultén L (1991).** Iron requirements in menstruating women.
*Am J Clin Nutr* 54:1047–58.

**Horwitt MK (1974).** Vitamin E: a re-examination. *Am J Clin Nutr* 27:1182–93.
Source of the 0.5 mg α-tocopherol per gram PUFA coupling.

**IZiNCG (2004).** Technical Document No. 1: zinc absorption by phytate:zinc ratio.

**WHO Expert Consultation (2004).** Appropriate BMI for Asian populations.
*Lancet* 363:157–63. Source of the 23 kg/m² cut-off.

Every formula in `micronutrient_models.py` carries its citation inline in the
`citation` field of its derivation record, so the source travels with the number
all the way to the UI.

---

## Frontend redesign — the design system

The first pass rewrote five steps individually. That left the app in a worse
state than it looked: each step still hand-rolled its own loading, empty and
error markup, so the same three situations appeared in eleven different shapes
and roughly half the steps had no empty state at all.

`src/ui.js` is now the single source for those primitives, and every one of the
eleven steps uses it.

**Loading is a skeleton, not a spinner.** A skeleton in the shape of the content
that is coming tells the user what to expect and stops the layout jumping when
data lands. A spinner tells them only that something is happening. Skeletons
respect `prefers-reduced-motion`.

**Every empty state offers an action.** "No data" is a dead end. "Nothing to
analyse yet — log a few days of meals" is a next step, and the button goes there.

**Every error offers a retry, and network errors say so.** Failed requests on
patchy mobile data are the normal case here, not an exception. `errorState()`
detects network failures and phrases them as connection problems rather than
showing a stack-trace-flavoured message to someone standing in a market with two
bars of signal.

**One chart theme.** Every Plotly chart in the app had hard-coded dark colours,
which meant all of them were invisible in light mode. `chartTheme()` derives from
the active theme, and all six charts read from it.

### A real gap this exposed

Six steps referenced design-system classes — `.sk-line`, `.empty-state`,
`.section-head` and about thirty more — that had no CSS at all. They were
rendering completely unstyled. Adding the design-system and step-component layers
to `custom_theme.css` fixed that. An automated check now confirms every class
used anywhere in the JS or HTML has a matching rule; the only remaining
"unstyled" name is `small`, which is an HTML element.

### Accessibility

- **Skip link** past eleven navigation items to the content.
- **Focus moves to the new section** on every step change. Without this a keyboard or screen-reader user stays parked on the button they just pressed with no indication the page changed.
- **Live regions** on loading and error states, so changes are announced.
- 58 ARIA attributes across the app; `role="radiogroup"` on the mood and language pickers, `aria-current` on the active nav item, `aria-valuenow` on progress bars.
- Toast close buttons raised to a 28px minimum target.

### Connection state

An offline banner appears when the browser reports no connection, in the user's
chosen language, and tells them their answers are held rather than lost.

### Indian-specific details in the step components

- **Grocery items strike through when ticked.** This list is used one-handed while walking around a shop; an item that stays visually identical after tapping it is useless.
- **Water shown as glasses, not millilitres.** "6 of 8 glasses" is something a person can check themselves against during the day. "1500 ml" is not.
- **Costs use tabular numerals** so a column of prices aligns, and Indian digit grouping throughout (₹1,23,456 not ₹123,456).
- **Day tabs fade at the scroll edge**, because on a phone with no visible scrollbar there is otherwise no clue that days 4–7 exist.
- **Mood and rating inputs are 56px tall**, chosen for thumb use rather than mouse use.

### Verification

All 20 JS modules parse, all imports resolve, 252 translation keys with exact
English/Hindi parity, every referenced CSS class defined, CSS braces balanced,
and the 53 backend tests still pass.
