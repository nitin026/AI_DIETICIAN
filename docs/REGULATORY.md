# Regulatory position

This document records what AI Dietitian is meant to do, how each feature could be read under Indian medical-device, telemedicine, professional and data-protection rules, and how the design keeps clinical judgement with registered professionals. It is an engineering record, not legal advice. **Have regulatory counsel review it before any launch to real patients.**

Last reviewed: 4 October 2026.

---

## 1. Intended use

> AI Dietitian gives adults in India general, personalised **nutrition information**: estimated energy and nutrient targets, meal ideas that respect their diet, culture, budget and stated health conditions, a food log, and reminders. Its outputs are information for the person to discuss with a doctor or registered dietitian. It does not diagnose, treat, cure, prevent or monitor any disease, and it is not a substitute for professional care.

**Not intended for:**
- Diagnosing any condition, including from lab reports or photos.
- Changing medicine doses (insulin, sulfonylureas, warfarin, diuretics and others).
- Use in emergencies. Emergency messages get fixed text pointing to 112 / 108 / Tele-MANAS 14416.
- Medical nutrition therapy without a clinician, for: dialysis or CKD stages 4–5, eating disorders, pregnancy with complications, children under 5, enteral or parenteral feeding.
- Children and teenagers without a parent's or guardian's consent.

Everything users see must stay inside this statement. Section 4 lists the wording rules.

---

## 2. Feature-by-feature assessment

Under the Medical Devices Rules 2017, as extended to all medical devices from 1 April 2020, software intended for diagnosis, prevention, monitoring, treatment or alleviation of a disease can be a medical device. CDSCO's 2025 draft guidance on medical device software follows the IMDRF SaMD risk approach: the weight of the information (inform, drive or diagnose/treat) combined with how serious the condition is. Risk classes run from A (lowest) to D.

The table below gives our engineering view of where each feature sits and what keeps it there. **Rows marked "Could be SaMD" need counsel's view first.**

| Feature | What it does | Our view | What keeps it informational |
|---|---|---|---|
| Nutrient targets (`nutrition_service`) | ICMR-NIN 2020 energy and protein, DGI 2024 My Plate, micronutrient RDAs | Wellness / general nutrition | Published population formulas; no disease claim; shown as estimates with sources |
| Condition-adjusted targets (CKD protein, potassium, sodium) | KDOQI 2020 protein by CKD stage; restrictions only when stage or labs justify them | **Could be SaMD** (informs management of a serious condition) | Advanced CKD and dialysis are *referred*, not planned for (`safety_gate`). Outputs are labelled for discussion with the treating nephrologist or dietitian. No deficit is applied in the conditions listed in `no_deficit_reasons` |
| Safety gate and red flags (`safety_gate`, `red_flags`) | Fixed rules that refer or escalate (pregnancy complications, eating-disorder signals, chest pain, low glucose, self-harm) | Triage support. Lowers risk; it does not diagnose | Deterministic and tested; never sent to a model; always tells the user to seek care. Not presented as a diagnosis |
| Lab report reading (`report_parser`) | Extracts values and lists findings "to discuss with your doctor" | **Could be SaMD** if read as interpretation | No diagnosis labels; nothing ticked automatically; values are stored only after the person confirms them; disclaimer on every result |
| Meal plans (`meal_planner`) | Deterministic exclusions and coverage, LLM-written dishes, template fallback | Wellness, with condition-aware food choices | Exclusion and safety screens run after the model; every number comes from code, not the model |
| Photo nutrition estimate (`chat_image_service`) | Recognises dishes; nutrition from IFCT composition | Wellness | Estimate ranges; the person confirms items before logging; never used to dose insulin |
| AI coach (chat, voice) | LLM answers grounded in retrieved guidelines | Wellness information | Red flags answered by rules first; answer guard removes never-serve foods; sources shown; consent required for AI processing |
| Clinician dashboard | Adherence, alerts and latest measurements for a verified clinician's own consenting patients | Clinical decision support for professionals. **Likely outside SaMD** if it only displays data, but confirm | Displays data and rule-based alerts only; no automated treatment recommendation |
| Trends (`observation_service`) | Charts of weight, waist and confirmed lab values | Wellness / personal record | No targets or interpretation beyond the Asian Indian waist cut-off |

**If counsel classifies any row as SaMD**, the likely route is Class A or B registration under the Medical Devices Rules 2017. That would need a quality management system (ISO 13485), risk management (ISO 14971), software lifecycle processes (IEC 62304), clinical evaluation and post-market surveillance. The model-change log in section 6 and the evals in `evals/` are the start of that evidence.

---

## 3. Practitioners and professional titles

- **Telemedicine Practice Guidelines 2020** (Board of Governors in supersession of the MCI, now under the NMC) govern consultations by registered medical practitioners (RMPs). The app is not a consultation platform. The "Ask a dietitian" feature routes a question to the clinic team; any doctor who then advises a patient is practising under those guidelines. Clinician accounts need a State Medical Council or NMC registration checked by an admin before clinic tools open (`clinician_router`).
- **Dietitians** are not RMPs. The National Commission for Allied and Healthcare Professions Act 2021 lists nutrition science and dietetics as allied health professions, with registers to be kept by state councils. Verify dietitian credentials, such as the Indian Dietetic Association's RD, against the relevant register as the state councils come into operation.
- **The product name "AI Dietitian"** may suggest a professional service. Counsel should confirm it does not misrepresent a regulated title. Alternatives such as "AI nutrition assistant" are lower risk.

---

## 4. Wording rules

These apply to user-facing text, LLM prompts, messaging templates, marketing and demo content.

| Do not say | Say instead |
|---|---|
| "You have anaemia / diabetes / CKD" | "Your haemoglobin is below the usual range; please discuss it with your doctor" |
| "Reverse / cure your diabetes", "diabetes reversal" | "Support your diabetes care with your doctor" |
| "Guaranteed weight loss", "clinically proven" (without a trial) | "Estimated", "based on ICMR-NIN guidelines" |
| "Prescription", "treatment plan", "diet prescription" | "Meal suggestions", "nutrition plan for discussion" |
| "Stop / change your medicine" | "Ask your doctor before changing any medicine" |
| Drink a fixed volume of water | "Drink water as your doctor advised" (fluid restriction is common in heart and kidney disease) |

How the rules are enforced:
- `answer_guard` removes cure, reversal and guarantee claims from model answers, alongside medicine-dose instructions and never-serve foods, and tells the reader it did.
- `health_warning_service` flags unsafe requests from users ("stop medication", "water fast", "detox").
- `report_parser` words findings as findings.
- `messaging.TEMPLATES` holds the only texts sent to phones.
- `tests/test_regulatory_wording.py` scans the frontend and templates for claim words.

Change any of these only with a matching test.

---

## 5. Human oversight

1. **Deterministic first.** Every number (targets, nutrition, exclusions) and every safety decision (refer, escalate, block) comes from tested code. The LLM writes prose and dish ideas inside those limits and is checked after it writes.
2. **Escalation, not advice, for risk.** Emergencies and high-risk profiles get fixed messages and helplines, and a high-risk item on the clinician dashboard.
3. **A human on request.** "Ask a dietitian" is available on every screen and in every safety referral.
4. **Clinicians see only what patients allow.** Access needs a verified registration, a care-team link and explicit, current consent. Every read is audited.
5. **The person confirms machine readings** (report values, photo items) before they are stored.
6. **Fail closed.** A missing configuration (AI consent, messaging credentials, webhook secret, production secrets) disables the feature rather than guessing.

---

## 6. Model and rule change log

Record every change to a model, prompt, rule table or reference dataset that can change what users see. List the evals run, which are in `evals/`. Run `python -m evals.run` (deterministic suites) on every change, and `python -m evals.run --llm` before each release.

| Date | Component | Change | Validation |
|---|---|---|---|
| 2026-10 | Energy model | Mifflin-St Jeor → ICMR-NIN 2020 (Schofield × 0.9, Indian activity factors, life stages) | `tests/test_clinical_engine.py`; reference adult matches ICMR tables |
| 2026-10 | Food composition | Hand-entered values → IFCT 2017 rows with source per item | `tests/test_ifct_dataset.py`, `tests/test_food_composition.py` |
| 2026-10 | Exclusions | Substring matching → token ontology (Jain, vrat, halal, allergens) | 30-persona suite `tests/data/exclusion_personas.json`; `evals` exclusions suite |
| 2026-10 | Red flags | English list → multilingual rule screen | `evals` red-flag suite; `tests/test_red_flags.py` |
| 2026-10 | LLM (chat, plans) | Groq `openai/gpt-oss-120b`; Gemini `gemini-2.5-flash` for photos and reports | `evals --llm` (injection, dish carbs, NutriBench). **Run before launch; not yet run on this branch** |
| 2026-10 | Retrieval | Multi-source ingest, reranker threshold | `tests/test_rag_retrieval_health.py` |

---

## 7. Data protection (DPDP Act 2023, DPDP Rules 2025)

Implemented:
- Itemised, versioned consent with withdrawal, enforced on every AI call.
- A privacy notice in English and Hindi (`frontend/privacy.html`).
- Data export (FHIR-shaped observations), erasure, and password change that signs out every device.
- Retention: chat 12 months, audit 24 months.
- An audit log of sign-ins, clinician reads, exports, deletions and safety triggers.
- Processors listed in `docs/PROCESSORS.md`.
- Guardian consent before a minor's profile is saved.

**Open before launch:**
- [ ] Verifiable parental consent (DPDP Rules 2025 r.10). Today's tick-box is an attestation only.
- [ ] Name a grievance officer and complete the placeholders in `privacy.html`.
- [ ] Data processing agreements with each processor; no-training tiers; region choices (`docs/PROCESSORS.md`).
- [ ] A breach response runbook: notify the Board and affected people. Use the audit log to scope who was affected.
- [ ] A consent-manager integration, if one is required for your category.
- [ ] Check whether the service could be notified as a Significant Data Fiduciary (health data at scale). If so, appoint a DPO, run a DPIA and arrange periodic audits.
- [ ] Email verification and password reset (needs an email provider).

---

## 8. Launch checklist (regulatory)

- [ ] Counsel's view on each "Could be SaMD" row in section 2, and on the product name.
- [ ] Intended-use text from section 1 in the app's About screen, the store listing and marketing.
- [ ] Marketing and demo scripts reviewed against section 4. No "reversal" language, including in investor demos.
- [ ] A clinical reviewer, such as a registered dietitian, signs off the meal-plan templates and the safety-gate thresholds.
- [ ] `evals --llm` run and archived with the release, and the model-change log updated.
