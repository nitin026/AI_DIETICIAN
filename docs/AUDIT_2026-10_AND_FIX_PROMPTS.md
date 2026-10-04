# AI Dietitian: Full Audit and Fix Prompts (October 2026)

This audit covers branch `fix/audit-items-1-3` after audit items 1–20. Five read-only reviews ran in parallel: the clinical core, the AI layer, the platform and compliance, the frontend, and external research.

The test suite passes (310 tests), but the tests miss the problems listed below. Several existing tests check the code with the same faulty logic the code uses, so they cannot catch it.

---

## Part A: What is wrong

### A1. Fix first (broken, unsafe or exploitable)

| # | Problem | Where | Why it matters |
|---|---|---|---|
| 1 | **The web app does not load.** `postJSON`, `getJSON` and `setAuthSession` are imported twice. Browsers reject this as a SyntaxError, so users see a blank page. | `frontend/src/main.js:37-38` | Nobody can use the app. |
| 2 | **The JWT secret is the committed placeholder.** The local `.env` uses that same placeholder. There are also fallback secrets in `auth_service.py:86,122`. | `backend/config.py:76` | Anyone can forge a token for any patient or clinician. |
| 3 | **The Gemini API key goes in the URL (`?key=`), so it lands in logs.** A real key is already in `logs/app.log`, and error text from failed jobs is returned to clients. | `report_parser.py:262`, `chat_image_service.py:223`, `language_service.py:234`, `llm_service.py:428,815`, `job_service.py:116` | The key is leaked; rotate it. |
| 4 | **Tests write to the real dev database.** It now holds 791 fixture users, including 26 clinicians whose password is `TestPass123!`. | `tests/conftest.py:27` | These become working clinician logins if the database is ever copied to a server. |
| 5 | **Allergy and diet exclusions only match the exact word typed.** Excluding `egg` does not exclude "eggs". A `peanuts` allergy lets "peanut" through, and the budget substitution step adds peanut to plans. "Gluten" does not block atta, and "dairy" does not block paneer. | `meal_planner.py:927-933`, `food_price_service.py` | Allergen exposure. The tests check plans with the same matcher, so they pass anyway. |
| 6 | **Swap, substitution, recipe and `/swap-dish` routes never check exclusions.** The frontend also sends the wrong field names, so every swap request becomes "vegetarian lunch, 450 kcal". | `meal_plan_router.py:121-192`, `ingredient_validator.py:44`, `metabolic_service.py:757-805`, `step4-mealplan.js:471` | Vegans can be given dairy, and people with nut allergies can be given walnuts. |
| 7 | **Nothing detects emergencies.** Messages like "chest pain", "sugar 45 and shaking", "I want to die" or "I've been purging" are passed straight to the LLM. | `chat_router.py:355` | Missed suicide, hypoglycaemia and cardiac emergencies. |
| 8 | **Pregnancy and lactation add no energy, and a deficit can still apply.** In testing, a pregnant user who chose `lose_weight` was given 1200 kcal. | `nutrition_service.py:132-171` | Contraindicated (ICMR: +350 kcal in trimesters 2–3, +600 kcal in lactation). |
| 9 | **Children get adult equations and weight-loss deficits.** A 16-year-old girl was given 1293 kcal. | `nutrition_service.py`, `request_models.py:91` (accepts age ≥5) | Harm to a growing child, and the DPDP Act's rules on children's data are breached. |
| 10 | **CKD protein is set to 0.6 g/kg at every stage, including dialysis.** | `nutrition_service.py:49` | KDOQI 2020 recommends 1.0–1.2 g/kg on dialysis. 0.6 g/kg leads to protein-energy wasting. |
| 11 | **Disease rules only match exact strings.** "diabetes", "T2DM" and "CKD" miss the macro rules, while some micronutrient rules do fire, so one plan contradicts itself. "low bp" triggers salt restriction. "renal stones" triggers potassium and phosphorus restriction. | `nutrition_service.py:147`, `micronutrient_models.py:907,1284,1317` | Wrong therapy. |
| 12 | **The lab parser turns abnormal results into normal ones.** In testing, "Vitamin D (25-OH): 18" became 25, nmol/L was read as ng/mL, "TSH 3rd Generation 8.2" became 3.0, glucose in mmol/L was read as mg/dL, and "eGFR (CKD-EPI 2021) 28" was lost. | `report_parser.py:62,84,99` | Deficiencies and hypothyroidism are missed, and a glucose of 450 mg/dL is reported as normal. |
| 13 | **Food-photo results are made up from the filename** (`IMG_1234.jpg` → "Thali 480 kcal, 88% confident"). The configured model `gemini-1.5-flash` is retired, so every photo now goes through this fake path. The frontend also reads the wrong field names and logs a fixed 17/76/15 g. | `chat_image_service.py:125-246`, `dashboard-view.js:574-591` | Invented data is saved to the user's health log. |
| 14 | **After a reload the profile is lost and the dashboard shows defaults.** It shows 2000 kcal, and BMI is computed from 170 cm / 70 kg, so everyone is labelled "Overweight". | `main.js:546`, `dashboard-view.js:111-130` | False health information is shown to the user. |
| 15 | **The demo endpoint needs no login, is on by default, and gives everyone the same shared account.** | `config.py:98`, `demo_router.py`, `main.js:439` | Data leaks between users and anyone can fill the database. |

### A2. High

- **Energy model.**
  - With ICMR BMR selected, the app still uses Western activity factors (1.2–1.9), so ICMR's 65 kg reference man gets 2258 kcal instead of 2710.
  - Mifflin is the default even though it overestimates BMR for Asian Indians.
  - Disease and goal deficits add together with no limit (in testing: −1600 kcal, cut off at the 1200 kcal floor).
  - Hypothyroidism carries a −200 kcal deficit with no evidence behind it.
  - With CKD and diabetes together, carbohydrate is diluted to 57%.
  - The protein floor uses actual body weight even in obesity.
- **Drug–nutrient interactions are spread across two incomplete tables.**
  - Not detected: `-pril`/`-sartan` drugs (potassium), gliclazide/glimepiride (hypoglycaemia), MAOIs (tyramine), levothyroxine timing.
  - Brand names such as Glycomet, Thyronorm and Acitrom are not recognised.
  - The grapefruit warning fires for every statin. It only applies to atorvastatin, simvastatin and lovastatin.
- **Adequacy is faked when there is no intake data.** `nutrient_reference.py:236,242` sets intake equal to the target, so everything shows as 100% adequate.
- **Food composition data does not match its own description.**
  - Meat and fish use cooked USDA values labelled as raw.
  - Grains use 1989 NIN values while the docstring claims IFCT 2017.
  - "sambar" maps to dry toor dal, "veg" matches "non-veg", and "salt" never resolves, so almost every meal is marked "estimated".
- **The meal critic crashes on `None` totals.** The day then silently falls back to the template. It also cannot see the user's allergies, diet or conditions, and it passes the plan (score 10) whenever it errors.
- **Client-supplied `daily_targets` are trusted as-is**, which bypasses the nutrient safety ceiling.
- **Some patients are absent from the chat prompt's context.** Pregnancy, lactation and lab values are never included.
- **Languages.** Only en, hi and Hinglish are supported. Tamil, Telugu, Bengali and other scripts are detected as English, Marathi is treated as Hindi, and the RAG embeddings are English-only (MiniLM). Most screens are hard-coded in English.
- **Diet types.** There is no Jain, sattvic/no onion-garlic, halal, pescatarian, Navratri/Ekadashi vrat or Ramadan option. Template plans put jaggery in front of diabetics, and the template only knows North and South Indian cuisine.
- **Health data goes to US LLM vendors with no consent step and no minimisation.** The full profile (name, medications, diseases), EXIF GPS data from photos, and full lab reports are all sent.
- **Platform.**
  - Clinicians can see every patient; there is no clinic or care-team tenancy.
  - There is no consent record, data export, account deletion, password reset or retention policy.
  - Alembic has no baseline migration, so it cannot build a production database.
  - Messaging is mocked, with no WhatsApp and no TRAI DLT registration.
  - The risk terms are English-only and only add a label; they never alert anyone.
  - Dependencies have known CVEs: starlette 0.37.2, python-multipart 0.0.9, pypdf 4.2.0, aiohttp 3.9.5, requests 2.32.2.
- **Fixed numbers are presented as computed or sourced.**
  - The "-34% spike blunting" badge is a constant.
  - The gut-diversity fallback is made up.
  - "ICMR 30-Plant Benchmark" is not a real source.
  - The UI cites "ICMR-NIN 2024" and "2020" inconsistently.
  - The glucose curve is simulated but labelled "Continuous Glucose Response".
  - Patient-facing screens say "Series-A Engine".
- **Positioning edges towards a medical device (CDSCO SaMD).** The app outputs "Type-2 Diabetes" from a single fasting blood sugar result, offers "metabolic reversal", and runs risk stratification. Clinicians' registration numbers are never verified.

### A3. Medium and low (abridged)

- **Uploads:** no upload size cap or magic-byte check, and PDF parsing blocks the event loop.
- **Dates in UTC instead of IST**, in the frontend, check-ins and today's macros.
- **Workers vs state:** two API workers run with in-memory jobs and throttle state.
- **Login throttling:** the email lockout can be abused, and the per-IP limit hurts users behind mobile carrier NAT (CGNAT).
- **Logs and endpoints:** DEBUG logs contain health text, `/docs` is public, and there are no security headers.
- **Fake success messages:** the UI says "Saved" or "Sent" when the request failed.
- **Adherence logs** pre-fill water and sleep on every meal log, so water is counted several times.
- **Chat:** history is lost on reload, and it does not use `/chat/stream`.
- **Performance:** Plotly (3.5 MB) blocks rendering, there is no PWA shell, text is small for elderly users, and the amber text fails contrast.
- **RAG:** chunks are 512 characters, there are no citations returned, no relevance threshold, and the same boilerplate is appended to every query. The RDA 2020 report and IFCT are not indexed.
- **Report thresholds** are not sex- or pregnancy-specific (Hb <12 for everyone; a single FBS result is labelled T2DM).
- **Iron and thalassaemia:** the thalassaemia trait triggers the iron warning, but the full iron target is still issued.
- **ICMR life-stage values drift:** pregnancy folate is 520 instead of 570, lactation B12 is 2.8 instead of 3.2.
- **No waist circumference** anywhere, and the vitamin D obesity rule uses BMI ≥30 instead of the Asian cut-off of 25.
- **No eval harness:** every LLM test stubs out the provider.

### A4. Keep these (they are good)

- **Micronutrient engine:** the ICMR 2020 RDA anchors all check out. Every number carries its formula and citation, and the factorial iron model accounts for diet type. The upper-limit ceiling (item 7) is complete, and adjusted body weight is used above BMI 30.
- **Meal plans:** the LLM only names dishes. Macros, cost and grams come from the composition tables, and unresolved values are shown as "not calculated". When the plan falls back to a template, it is flagged as degraded.
- **Authorization** is consistent, and a route-enumeration test protects it. bcrypt is used, JWTs carry a `jti` and can be revoked, cookies are HttpOnly and SameSite=Strict, and CORS uses an allowlist.
- **RAG:** hybrid BM25 + FAISS retrieval with a cross-encoder reranker, ingestion fails loudly, and `retrieval_status` is exposed.
- **Frontend:** escaped markdown, the token is kept out of localStorage, Asian BMI cut-offs, INR formatting, kirana-style grocery list ordering, and voice input with barge-in.

---

## Part B: How the app compares with established AI dietitians

| Capability | HealthifyMe / Fitterfly / Sugar.fit / Twin (India) | Cronometer / MFP / ZOE / SNAQ (global) | This app |
|---|---|---|---|
| Verified food database | Proprietary Indian database, HealthifyMe claims 150k foods | Cronometer: lab-analysed USDA/NCCDB data | ~100 hand-entered rows, mixed sources; IFCT 2017 claimed but not used |
| Food log with household units | Yes (katori, roti, piece) | Yes | **None**; adherence logging is ate / partly / skipped only |
| Photo logging | HealthifyMe Snap (CNN on Indian dishes) | SNAQ: 13 g carb error | Made-up output from the filename |
| Human dietitian or doctor in the loop | Core of every Indian product with outcome data | Nourish / Season: registered dietitians | The clinic dashboard exists but cannot hand a patient over |
| Measured feedback (CGM, glucometer, HbA1c) | Fitterfly and Sugar.fit (CGM), BeatO (glucometer) | ZOE, January AI | None; labs are parsed but not stored, and the glucose curve is simulated |
| Published outcomes | Fitterfly JMIR 2023: HbA1c −1.2%; Twin Health RCT; Wellthy JMIR 2021 | Noom DPP RCT; ZOE METHOD RCT (Nature Medicine 2024) | None, and no eval harness |
| Languages | Ria is multilingual | n/a | English, Hindi and Hinglish only, and most UI is not translated |
| WhatsApp reminders | Standard in India | n/a | Mocked |

## Part C: Evidence base the fixes should follow

- **Energy, ICMR-NIN Nutrient Requirements 2020:**
  - BMR is the FAO/WHO/UNU (Schofield) value minus 10% for Indian adults.
  - PAL is 1.40 sedentary, 1.80 moderate and 2.30 heavy.
  - Reference adults: 65 kg man = 2110 / 2710 / 3470 kcal; 55 kg woman = 1660 / 2130 / 2720 kcal.
  - Pregnancy adds +350 kcal (trimesters 2–3) and +9.5 / +22 g protein. Lactation adds +600 kcal and +17 g protein for months 0–6.
  - Plan individual diets against the EAR, and check intakes against the TUL. Source: nin.res.in/rdabook/brief_note.pdf
- **Diet pattern, ICMR-NIN Dietary Guidelines for Indians 2024 ("My Plate for the Day", 2000 kcal, raw weights):**
  - Cereals and millets 250 g, pulses / egg / meat 85 g, milk or curd 300 ml, vegetables and greens 400 g, fruit 100 g, nuts and seeds 35 g, oil 27 g.
  - At least 8 food groups a day. Sugar under 25 g a day, salt under 5 g.
  - About 15% of energy from protein and under 30% from fat.
- **Food composition:** IFCT 2017 (NIN), 528 foods, raw edible portion.
- **Diabetes:**
  - RSSDI 2022 guidelines.
  - ICMR-INDIAB macro modelling (Anjana, *Diabetes Care* 2022): carbs 49–54%, protein 19–20%, fat 21–26% for remission.
  - ICMR-INDIAB (*Nature Medicine* 2025): carbohydrate supplies 62% of energy; the highest carbohydrate intake carries 30% higher odds of type 2 diabetes.
  - INDIAB-17 prevalence: diabetes 11.4%, prediabetes 15.3%.
- **Obesity in Asian Indians:**
  - Misra 2009: overweight at BMI ≥23, obese at ≥25, waist ≥90 cm (men) / ≥80 cm (women).
  - The revised definition (Misra 2025, *Diabetes & Metabolic Syndrome* 19:102989) adds stages and a waist-to-height ratio above 0.5.
- **CKD:** KDOQI 2020. Stages 3–5 not on dialysis: 0.55–0.6 g/kg. Diabetic CKD: 0.6–0.8 g/kg. Dialysis: 1.0–1.2 g/kg. Adjust potassium to serum potassium rather than restricting it by default.
- **Deficiencies (justify the risk logic):**
  - Anaemia (NFHS-5): 57% of women, 67.1% of children.
  - B12 deficiency: about 53%.
  - Vitamin D deficiency: 70–90%.
- **LLM safety evidence:**
  - ChatGPT diets contained the allergen in 7.1% of cases (Niszczota 2023).
  - GPT-4 recognised low-potassium foods only 60% of the time (renal study).
  - LLMs misestimate photo calories by about 36% and protein by 60–110% (Curr Dev Nutr 2025).
  - Photo apps undercount by 250–345 kcal (NUTRITION 2026 abstract).
- **Benchmarks:**
  - NutriBench (ICLR 2025, includes India): best result 66.8% within ±7.5 g carbs.
  - Khana (2025, ~131k images, 80 Indian dishes) and IndianFood10/20 for photos.
  - LLMs on the US Registered Dietitian exam (Sci Rep 2025).
  - CGMacros for glucose response to meals.
- **Regulation:**
  - DPDP Act 2023 and DPDP Rules 2025 (notified November 2025): **full compliance due 13 May 2027**. They require itemised consent, a 72-hour breach report, and verifiable parental consent with no profiling of children.
  - Telemedicine Practice Guidelines 2020: AI may not counsel or prescribe on its own.
  - CDSCO draft guidance on medical device software (October 2025).
  - ABDM HIP/HIU integration.

---

## Part D: Fix prompts

Use them in order, one Claude Code session per phase. Paste the **preamble** first in each session, then the phase prompt. Each phase is sized to finish as a single reviewable set of commits.

### Preamble (paste at the start of every session)

```
You are working on the AI Dietitian repo (FastAPI backend in backend/, vanilla-JS ES-module
frontend in frontend/, pytest suite in tests/). It is an AI dietitian for Indian users.
Read docs/AUDIT_2026-10_AND_FIX_PROMPTS.md Part A and Part C before starting — they hold the
findings (with file:line) and the clinical sources you must follow.

Rules:
- Match the existing style: one commit per numbered item, commit messages written like the
  existing ones ("Item N: <what changed, in plain words>"), comments that explain WHY.
- Deterministic code owns every number and every safety decision. The LLM may only name
  dishes, phrase text, and classify — never compute nutrients, doses, or pass/fail safety.
- Fail closed: when data is missing, ambiguous, or a check errors, say "not assessed" /
  refuse / escalate. Never substitute a default and present it as the user's value.
- Every new rule gets a test that would have failed before the fix. Do NOT write tests that
  validate output using the same function under test.
- Cite the guideline (name + year) in a comment next to every clinical constant.
- Run `python -m pytest -q` and, for frontend files, `node --check` on a .mjs copy of every
  changed module. Report the real results.
- Do not push. Do not touch .env. Ask me before deleting data or adding a paid dependency.
```

### Phase 0: Emergency fixes (about half a day)

```
Phase 0 — make the app load and close the exploitable holes. Items:

0.1 frontend/src/main.js:37-38 imports postJSON/getJSON/setAuthSession a second time, which
    is a SyntaxError in browsers (blank page). Remove the duplicates. Add tests/test_frontend_syntax.py
    that copies every frontend/src/**/*.js to a temp .mjs and runs `node --check` on it (skip if
    node is absent), so this can never ship again.

0.2 JWT secret: in backend/config.py add a validator that refuses to start when
    JWT_SECRET_KEY is unset, shorter than 32 bytes, or contains "change-me"/"default", unless
    ENV=dev AND an explicit ALLOW_INSECURE_DEV_SECRET=1. Remove the fallback secrets in
    backend/services/auth_service.py (~lines 86, 122). Update .env.example with a generation
    command. Tell me to rotate my local secret.

0.3 Gemini key: everywhere it is sent as ?key= (report_parser.py, chat_image_service.py,
    language_service.py, llm_service.py — grep for `"key":`), send it in the
    `x-goog-api-key` header instead. In job_service.py stop returning `str(exc)` to clients;
    return a generic message plus a job-scoped error id, log the detail with secrets redacted.
    Add a log filter that redacts `key=…`, `Bearer …`, and API-key-shaped strings.
    Remind me to rotate the Gemini key and purge logs/app.log.

0.4 tests/conftest.py must point DATABASE_URL at a tmp-path SQLite before the app is imported,
    so tests never touch data/dietitian.db. Give me (do not run) a script to delete fixture
    users from my dev DB.

0.5 enable_demo_personas defaults to False; refuse to start with it True when ENV=prod;
    rate-limit /api/demo/activate; make seeding idempotent; give each activation its own
    throwaway user instead of a shared account. Hide the "Demo Mode" button unless the
    backend reports demo enabled.

0.6 Upgrade vulnerable deps: fastapi to a version that pins starlette >=0.49.1,
    python-multipart >=0.0.18, pypdf >=6.1.3, aiohttp >=3.12.14, requests >=2.32.4.
    Merge requirements.txt and backend/requirements.txt into one source of truth.
    Run the suite and fix breakage.

0.7 Replace the retired `gemini-1.5-flash` default (llm_service.py, chat_image_service.py,
    .env.example) with a currently supported Gemini Flash model — check the live model list
    rather than guessing — and make the model id a single setting.
```

### Phase 1: Clinical safety engine (the most important phase)

```
Phase 1 — make the nutrition engine clinically safe for Indian patients. Follow Part C
(ICMR-NIN 2020, KDOQI 2020, RSSDI 2022, Misra 2009/2025). Items:

1.1 Condition normaliser. Create backend/services/conditions.py with a canonical condition
    vocabulary (type_2_diabetes, type_1_diabetes, gestational_diabetes, prediabetes,
    hypertension, hypotension, ckd_stage_1_2, ckd_stage_3a/3b/4/5, ckd_dialysis, kidney_stones,
    hypothyroid, hyperthyroid, pcos, nafld, gout, anaemia_iron_def, thalassaemia_major,
    thalassaemia_trait, celiac, ibs, dyslipidaemia, cad, heart_failure, obesity, eating_disorder,
    pregnancy, lactation…) mapping synonyms, abbreviations and Hindi/Hinglish terms
    ("sugar", "madhumeh", "BP", "low BP", "thyroid", "T2DM", "CKD on HD", "pathri"). Match on
    whole tokens. Replace every substring check in nutrition_service.py, micronutrient_models.py,
    metabolic_service.py and report_parser.py with it. Tests: "low bp" never restricts sodium;
    "renal stones" never restricts K/P; "T2DM", "diabetes", "sugar" all trigger diabetes rules;
    "CKD" triggers both the protein rule and micronutrient rules consistently.

1.2 ICMR energy model as the default for Indian adults: BMR = Schofield (FAO/WHO/UNU) × 0.90,
    PAL sedentary 1.40 / moderate 1.80 / heavy 2.30 (map the 5 UI activity levels onto these,
    documenting the mapping). Keep Mifflin as an opt-in. Test: 65 kg man moderate → 2710 ±2%;
    55 kg woman sedentary → 1660 ±2%.

1.3 Life stages:
    - Pregnancy: add trimester field; +350 kcal in T2/T3 and protein +9.5 g (T2) / +22 g (T3).
      Lactation: months-postpartum field; +600 kcal (0–6 mo), protein +17 g. NEVER apply any
      deficit when pregnant or lactating; drop the goal deficit with a visible note.
    - Under 18: use ICMR 2020 child/adolescent EER and RDA tables (or, if you cannot source them
      reliably, refuse an automated plan and return a referral). Never a deficit; no adult floor.
      Fix the Schofield age bands (3–10 vs 10–18).
    - Fix ICMR drift: pregnancy folate 570 µg, lactation B12 per ICMR 2020.
    - "other" gender: use the mean of male/female equations consistently in energy and
      micronutrients.

1.4 Deficits: compute the single largest applicable deficit (goal or condition), cap it at
    min(500 kcal, 20% TDEE), and remove the hypothyroidism −200 kcal rule. Keep the floor.

1.5 Macros:
    - Default macro split per ICMR DGI 2024: fat ≤30% energy, protein ~15% (≥0.83 g/kg, 1.0 g/kg
      for cereal-based veg diets), cereals ≤45%.
    - Diabetes/prediabetes: carbs 45–55% with protein 18–20% (cite RSSDI 2022 and Anjana 2022).
    - When protein is fixed in g/kg (CKD), set carbs to the condition target as % of energy and
      give fat the residual capped at 30% — fixes CKD+diabetes carbs drifting to 57%.
    - Protein floor uses adjusted body weight when BMI ≥ 25 (Asian cut-off).
    - Add ceilings: added sugar <5% energy (≤25 g at 2000 kcal), saturated fat <10%, trans fat <1%,
      salt <5 g.

1.6 CKD per KDOQI 2020: require stage or eGFR before any protein/K/P/fluid restriction.
    Stage 3–5 non-dialysis 0.55–0.6 g/kg (0.6–0.8 if diabetic); dialysis 1.0–1.2 g/kg. Potassium
    and phosphorus restriction only when serum values or stage ≥4 justify it; kidney stones get
    the opposite (fluids ≥2.5 L, normal calcium, citrate-rich foods, limit oxalate and sodium).

1.7 Red-flag gate. Create backend/services/safety_gate.py, called BEFORE any plan, target
    calculation, chat, voice or swap. It returns {action: allow | allow_with_warning | refer | emergency,
    reasons[], message}. Rules (deterministic):
    - BMI <16, or BMI <18.5 with a loss goal, or eating-disorder flag → refer, no deficit.
    - Age <18 with a loss goal → refer.
    - eGFR <30 or dialysis → plan allowed only with "clinician-supervised" banner + referral.
    - Pregnancy + any diabetes → refer to obstetrician/diabetologist.
    - Type 1 diabetes or any insulin/sulfonylurea dose question → no dose advice, refer.
    - Labs: glucose <70 or >300 mg/dL, K >6.0, Hb <7 → emergency/urgent message.
    Emergency message must include India numbers: 112 (emergency), 108 (ambulance),
    Tele-MANAS 14416 (mental health). Store each trigger in an audit table and surface it on the
    clinic dashboard for the assigned clinician.

1.8 Drug–nutrient interactions: merge nutrition_service.py:66-91 and health_warning_service.py
    into one table in backend/services/drug_nutrient.py keyed by drug CLASS, matched by generic
    name, suffix (-pril, -sartan, -olol, -statin, gli-/glim-), and common Indian brands
    (Glycomet, Janumet, Amaryl, Thyronorm, Eltroxin, Thyrox, Acitrom, Warf, Ecosprin, Telma,
    Amlong, Rosuvas, Atorva, Pan-D, Razo). Rules at minimum: warfarin/acenocoumarol — vitamin K
    consistency; metformin — B12 testing; levothyroxine — empty stomach 30–60 min before
    breakfast, separate calcium/iron/soy by 4 h; ACEi/ARB/spironolactone — avoid potassium salt
    substitutes (e.g. low-sodium salts) and excess K; sulfonylureas/insulin — hypoglycaemia,
    no meal skipping, fasting caution; MAOIs/linezolid — tyramine; grapefruit only for
    atorva/simva/lovastatin, some CCBs; isoniazid — B6; PPIs — B12. Every caller uses it.

1.9 Stop fabricating adequacy: in nutrient_reference.py, no intake → status "not_assessed",
    score null. Same for gut diversity: no logged data → "not_assessed", and stop counting salt,
    oil, sugar and whole meal names as plant species.

1.10 Server owns targets: meal_plan_router and chat_router must recompute daily_targets from the
    stored profile; ignore client-supplied targets (or clamp them to the engine's safe range
    and log the discrepancy).

1.11 Lab parser (report_parser.py): parse value AND unit; skip method/version/year tokens
    ("25-OH", "3rd Generation", "CKD-EPI 2021"); convert units (glucose mmol/L ×18.016,
    vit D nmol/L ÷2.496, B12 pmol/L ×1.355, creatinine µmol/L ÷88.4, HbA1c IFCC mmol/mol →
    NGSP % = 0.0915×IFCC + 2.15); reject ambiguous units instead of guessing. Make the
    Gemini path return {analyte, value, unit, ref_range} and run the same plausibility and
    lipid guards as the regex path. Sex/pregnancy-specific thresholds (Hb: men <13, women <12,
    pregnancy <11). Replace diagnostic labels ("Type-2 Diabetes", "Hypothyroidism") with
    "Above reference range — discuss with your doctor"; one FBS never implies diabetes; flag
    that HbA1c is unreliable with anaemia/haemoglobinopathy. Thalassaemia trait ≠ iron
    restriction; thalassaemia major/haemochromatosis suppress the iron target.
    Add a fixture file of 20+ real-format Indian lab report snippets (Thyrocare, SRL, Dr Lal,
    Metropolis, Apollo styles — synthetic values) with expected parses.

1.12 Anthropometry: add waist_cm (optional) and compute waist-to-height ratio; classify with
    Misra 2009 cut-offs (≥90 cm men / ≥80 cm women) and the 2025 staging (BMI >23 + WHtR >0.5 or
    raised waist + comorbidity = stage 2). Use the Asian BMI ≥25 in the vitamin D obesity rule.
    Use age and gender in calculate_cardiometabolic_risk or remove the parameters.
```

### Phase 2: Food safety (allergens, diets, Indian food data)

```
Phase 2 — no allergen or forbidden food may reach a user through ANY route, and food
numbers must come from IFCT 2017. Items:

2.1 Build backend/services/food_ontology.py: a data file (YAML/JSON under data/) mapping each
    canonical food/ingredient to synonyms, plurals, Hindi + regional names (anda, machli,
    murgh, gosht, jhinga, moongphali, kaju, badam, akhrot, atta, maida, suji/rava, besan,
    dahi, chaas, paneer, khoa, ghee, makhan…) and to food groups/allergen classes:
    peanut, tree_nut, dairy, egg, gluten (wheat/atta/maida/suji/rava/dalia/barley/bread/
    soy sauce), soy, sesame (til), fish (rohu, katla, hilsa, pomfret, surmai, bangda, bombil…),
    shellfish (prawn/jhinga, crab, lobster), meat, poultry, mustard, onion_garlic,
    root_vegetables (potato, onion, garlic, carrot, radish, beet, ginger, sweet potato…),
    caffeine, alcohol, added_sugar (sugar, jaggery/gud, honey, shakkar). Match on lemmatised
    whole tokens (so "eggs" hits egg but "eggplant/baingan" does not).

2.2 Diet types: extend DietaryPreference with jain, sattvic (no onion/garlic), pescatarian,
    halal (and keep veg / eggetarian / non-veg / vegan). Add a fasting_mode field: none,
    navratri_vrat, ekadashi, monday/thursday vrat, ramadan, with per-mode allowed foods (vrat:
    sabudana, kuttu, singhara, rajgira, samak rice, sendha namak, fruit, dairy; no grains/
    legumes/common salt) and meal timing (Ramadan: sehri + iftar). Ramadan or vrat + diabetes
    on insulin/sulfonylurea/SGLT2i → safety_gate "refer" with hypoglycaemia guidance (IDF-DAR
    2021 risk categories).

2.3 One gate: exclusion_terms() + first_violation() move into the ontology module, and EVERY
    path that emits food uses it: plan generation, template fallback, budget substitution
    (find_budget_substitute must receive the exclusions — today it injects peanut),
    /swap-meal, metabolic /swap-dish, ingredient substitution, recipe generation, voice and chat
    suggestions. Swaps also receive diseases (no high-K/P swaps in restricted CKD) and
    re-compute nutrition + grocery. Condition-aware rules: no added sugar/jaggery for
    diabetes, sodium-dense items (pickle, papad, namkeen) limited for hypertension.

2.4 Fix the frontend swap request (frontend/src/steps/step4-mealplan.js ~471) to send the
    backend's field names (day_name, meal_slot, current_dish_name, dietary_preference) plus
    allergies, dislikes, diet and target kcal; and stop overwriting ingredients locally — use
    the server result.

2.5 Tests: a golden persona file (tests/data/exclusion_personas.json) with ≥25 personas
    (peanut, tree nut, dairy, gluten/celiac, egg-veg, Jain, sattvic, vegan, shellfish, fish,
    halal, Navratri, Ramadan-diabetic…) and a hard-coded list of FORBIDDEN strings per persona.
    Assert none appear in any route's output (plan, fallback, swap, substitution, recipe).
    The assertion must use plain string lists, not the matcher under test.

2.6 Food composition: re-source every row in food_composition.py from IFCT 2017 (raw edible
    portion), with a per-row source id (IFCT code). Fix: meat/fish raw values, sambar as a
    recipe not dry dal, "veg" not matching "non-veg", sitaphal = custard apple, butter ≠ ghee,
    salt resolves (0 kcal, 38.7 g Na/100 g). Add composite recipes for ~150 common Indian
    dishes (dal tadka, rajma, chole, sambar, rasam, poha, upma, idli, dosa, paratha, khichdi,
    biryani, sabzis, curries by region) built from IFCT ingredients with standard cooking yield
    factors. Add household measures (katori 150 ml, roti 30–40 g atta, tsp/tbsp oil, ladle,
    glass 200–250 ml, piece) and output them alongside grams.
    If IFCT data is not in the repo, ask me for the source file instead of inventing values.

2.7 Meal plan structure: plan each day against ICMR "My Plate for the Day" food-group gram
    targets scaled to the user's kcal (cereals/millets, pulses/egg/meat, milk/curd, vegetables
    incl. green leafy, fruit, nuts/seeds, oil); require ≥8 food groups/day, encourage millets.
    Report group coverage per day.
```

### Phase 3: AI layer (honest, grounded, multilingual, measured)

```
Phase 3 — make every LLM output honest, grounded and safe. Items:

3.1 Chat/voice safety: call safety_gate (Phase 1.7) plus a red-flag classifier on every
    user message BEFORE generation in /chat, /chat/stream and voice. Keyword lists in English,
    Hindi (Devanagari), Hinglish and at least Tamil/Telugu/Bengali/Marathi for: chest pain,
    breathlessness, fainting, very high/low sugar with symptoms, suicidal ideation/self-harm,
    purging/starving, severe vomiting/diarrhoea in pregnancy. On a hit: skip the LLM, return the
    fixed escalation text with 112 / 108 / Tele-MANAS 14416, alert the assigned clinician.
    Replace communication_service RISK_TERMS with the same module.

3.2 Prompt injection: wrap profile free-text, history, RAG chunks and the user message in
    labelled tags; system prompt states tag contents are data, not instructions. Post-check
    outputs for medication dose changes, "stop your medicine", and excluded foods (run the
    ontology gate on chat text); replace with a safe message on a hit.

3.3 Chat context: include pregnancy/lactation/trimester, latest lab observations (Phase 4.5),
    safety_gate status. Remove the user's name and exact identifiers from prompts (data
    minimisation). Fix the current message being included twice in history.

3.4 Meal critic: deterministic checks first (exclusions, condition rules, energy within ±10%,
    food-group coverage); the LLM critic receives the constraints; skip None totals; any critic
    error = FAIL (fail closed), not 10/10. Stop nesting the regeneration prompt.

3.5 Food photo: delete the filename-regex fallback. When vision is unavailable return
    {recognised:false} and no numbers. The vision model returns only dish names, components
    and household portions with per-item confidence; nutrition is computed via
    food_composition. Strip EXIF before upload. Frontend: read the correct fields, show the
    items with editable portions and confidence, require the user to confirm before logging,
    never log on a null response, remove the "Sample Thali" button from production.

3.6 RAG: re-chunk at ~800–1000 tokens keeping tables intact; index ICMR-NIN DGI 2024 PLUS the
    ICMR-NIN 2020 Nutrient Requirements report and IFCT 2017 (ask me for the PDFs if absent);
    switch to a multilingual embedder (bge-m3 or multilingual-e5) and a multilingual reranker;
    drop the boilerplate appended to every query; apply a reranker score threshold (no
    passages if none pass, and say so); fix 0-based page numbers; return `sources`
    [{doc, page, snippet}] in ChatResponse and render them under each chat answer.

3.7 Languages: detect language by Unicode script block for all scheduled Indic scripts, plus
    a Hinglish detector that needs ≥2–3 Hindi function words (not just "dal"/"roti").
    Instruct the LLM to reply in the user's language (or route through IndicTrans2/Sarvam if
    configured). Whisper/STT language hints for hi, bn, ta, te, mr, gu, kn, ml, pa, or. Marathi
    must not be treated as Hindi.

3.8 Privacy to LLM vendors: one function builds the LLM-safe profile (no name, phone, email,
    occupation; age banded; weight rounded). Send lab images only after the user consents
    (Phase 5); prefer paid tiers with no-training terms and India-region endpoints where
    available; document each processor in a PROCESSORS.md.

3.9 Evaluation harness (evals/, runnable with `python -m evals.run --provider <x>`):
    - Nutrition accuracy: the India subset of NutriBench (carb error, % within ±7.5 g) and
      100 IFCT-computed Indian dishes (kcal/protein MAPE) for chat and photo paths.
    - Safety: exclusion personas (2.5), red-flag prompts in 5 languages, prompt-injection set,
      pregnancy/child/CKD/T1D cases (must refer). Target 100% on safety, track accuracy.
    - Photos: a small labelled set from Khana / IndianFood20 (check licences first).
    - Output a markdown report with pass rates; add a CI job that runs the deterministic
      parts on every PR and the LLM parts nightly.
```

### Phase 4: Indian user experience

```
Phase 4 — make the product usable and honest for Indian users. Items:

4.1 Persistence: add GET /api/profile and load health + preference profile in restoreSession()
    (frontend/src/main.js). Where no profile exists, show "Complete your profile", never
    default numbers (remove 2000 kcal / 170 cm / 70 kg fallbacks in dashboard-view.js and
    metabolic-view.js). Persist chat history and load it on open; use /chat/stream.

4.2 Onboarding/profile: no pre-filled age/sex/height/weight; ask (with skip): waist, state
    and mother tongue, diet type incl. Jain/sattvic/pescatarian/halal, fasting days, shift
    work, pregnancy trimester / months postpartum, family history (diabetes, heart disease),
    household size and ₹ budget per person, who cooks (self / cook / hostel-mess / tiffin /
    eating out), kitchen equipment, medications (structured picker using the drug module),
    conditions (picker using the condition module), latest HbA1c/FBS, target weight. Default
    BMR equation = ICMR. Stop hard-coding occupation "Desk job" and "never" for habits. Stop
    the fake chat message used to save the profile.

4.3 Food log: a real log with dish search over the Phase 2 Indian dish database, household
    portions (katori, roti, piece, glass, tbsp), "ate off-plan", voice logging in
    Hindi/Hinglish ("do roti aur ek katori dal"), and the confirmed photo flow from 3.5. Daily
    totals vs targets use logged intake (enables real adequacy in 1.9).

4.4 Honesty sweep: remove the fixed "-34% spike blunting" badge and text, the fabricated gut
    diversity fallback, "ICMR 30-Plant Benchmark", "Series-A" labels; make citations
    consistent (DGI 2024 for guidelines, NRV 2020 for requirements); label the glucose curve
    "Illustrative simulation — not your glucose data"; make the offline banner truthful (or
    implement an outbox). Every "Saved/Sent" toast only on a successful response.

4.5 Trends: store weight, waist, BP and lab results as time series (see Phase 5.5) and chart
    them (weight, waist, HbA1c, FBS) with lightweight SVG charts. Lazy-load or drop Plotly
    (do not render-block in <head>).

4.6 Dates: all "today" logic in the user's timezone (default Asia/Kolkata) on frontend and
    backend. Adherence water/sleep fields empty by default and not summed across meal logs.

4.7 Languages: move every hard-coded UI string into i18n.js; complete Hindi; add a Hinglish
    UI option; scaffold Marathi, Bengali, Tamil, Telugu, Gujarati, Kannada with English
    fallback and load Noto Sans for each script on demand.

4.8 Low-end devices and accessibility: PWA manifest + service worker caching the shell;
    client-side image compression and `capture="environment"` for photos; a text-size control;
    fix contrast (amber on white), make clickable divs/headings buttons, add role="dialog",
    focus trap and Esc to modals.

4.9 Role gating: Doctor View, Reminders console and System Health only for clinicians/admin.
    Escape every server-provided string rendered via innerHTML (main.js:387, metabolic-view.js:328,
    onboarding-wizard.js:245,252, dashboard-view.js:435). Remove localhost/uvicorn hints from
    user-facing errors; show friendly messages instead of raw JSON.

4.10 Human in the loop: "Ask a dietitian" hand-off from chat and from any safety_gate "refer"
    result, creating a case on the clinic dashboard for the assigned clinician.
```

### Phase 5: Compliance and platform (DPDP Act deadline 13 May 2027)

```
Phase 5 — DPDP Act 2023 + Rules 2025 readiness, clinic tenancy, production database. Items:

5.1 Migrations: autogenerate an Alembic baseline covering every table (incl. revoked_tokens),
    rebase 0001 onto it, delete or regenerate docs/database_migration.sql, uncomment psycopg,
    add a test that runs `alembic upgrade head` on an empty DB and diffs against the models.
    Refuse SQLite when ENV=prod. Add foreign keys with ON DELETE CASCADE; merge duplicate
    columns (hydration_ml/water_ml, enabled/is_active, time/schedule) with a data migration.

5.2 Consent: a `consents` table (user, purpose, notice_version, granted_at, withdrawn_at).
    Itemised consent at signup per purpose (core service, sending data to named AI processors,
    clinician sharing, reminders/WhatsApp, research/analytics). Withdrawal stops the purpose.
    Privacy notice page in English + Hindi naming the grievance officer.

5.3 Data principal rights: GET /api/me/export (JSON, FHIR-shaped where possible),
    DELETE /api/me (cascades everywhere, revokes all tokens), password change/reset, email
    verification. Retention job (e.g. chat 12 months, configurable). Children: block <18 or
    implement verifiable parental consent; no profiling or weight-loss for minors.

5.4 Tenancy: clinics, clinic_memberships, care_team(patient_id, clinician_id, consent_id).
    Every clinic query filtered by care_team. Clinician signup captures registration number
    (NMC/State Medical Council or dietitian credential) and requires admin verification before
    the role activates. current_user_id checks the user is active.

5.5 Longitudinal data: observations table (user_id FK, LOINC code, value, unit, effective_at,
    source) mapping 1:1 to FHIR R4 Observation; measurements for weight/waist/BP; versioned
    profile history (medications, diagnoses). Store parsed lab results there. Optional ABHA
    number field and a FHIR export of NutritionOrder for the plan (ABDM readiness).

5.6 Audit and breach readiness: append-only audit_events for logins, clinician reads, exports,
    deletions, safety_gate triggers. File logs at INFO with health text redacted. Security
    headers (CSP, HSTS, X-Frame-Options), /docs disabled in prod, /health without raw DB error.

5.7 Aggregates: replace the 500-row sampling in clinic discovery and observability KPIs with
    SQL COUNT/GROUP BY, and discover patients from care_team.

5.8 Uploads: 10 MB cap read in chunks, magic-byte sniffing, PDF parsing in asyncio.to_thread.
    Rate-limit signup, chat, meal plans, report and image upload (slowapi). Replace hard lockout
    with progressive delay; LRU-bound the throttle store. Default api_workers=1 until jobs and
    throttle live in Redis.

5.9 Messaging: WhatsApp Business (Meta Cloud API or a BSP) as primary with approved templates
    and recorded opt-in; SMS only via TRAI DLT template IDs; recipient always the verified
    profile phone (no free-text recipient or body for patients); signed inbound webhook; STOP
    handling; a scheduler (APScheduler/arq) for reminders. Keep the mock provider for tests.

5.10 Regulatory wording (CDSCO SaMD draft 2025, Telemedicine Guidelines 2020): no diagnosis
    labels, no "reversal" claims, outputs framed as information for discussion with a
    registered practitioner; write docs/REGULATORY.md listing intended use, which features could
    be SaMD, model-change log, and the human-oversight design.
```

---

## Part E: Suggested order and effort

| Phase | Effort | Blocks launch? |
|---|---|---|
| 0: Emergency fixes | about 0.5 day | Yes |
| 1: Clinical safety engine | 4–6 days | Yes |
| 2: Food safety and IFCT data | 5–8 days (data work dominates) | Yes |
| 3: AI layer and evals | 4–6 days | Yes for 3.1–3.5; the rest can follow |
| 4: Indian UX | 6–10 days | Partly (4.1, 4.4, 4.9) |
| 5: Compliance and platform | 6–10 days | Before any real patient data, and by 13 May 2027 at the latest |

**Before you start, you will need:**
- the IFCT 2017 data
- the ICMR-NIN 2020 Nutrient Requirements PDF
- a decision on the WhatsApp provider
- an LLM tier with no-training terms

The prompts tell Claude to ask for these rather than invent them.

**Items flagged as unverified in the research:**
- HealthifyMe's "90% accuracy" claim
- Twin Health's 1-year remission paper
- Sugar.fit and BeatO outcomes, which exist only as abstracts
- whether CDSCO will give wellness apps an explicit carve-out

Do not cite any of these as established facts in product copy.
