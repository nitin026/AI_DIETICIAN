# Data processors

This lists every third party that can receive personal or health data from AI Dietitian. It covers what each receives and why, and how to configure each one. Under the Digital Personal Data Protection Act 2023 and the DPDP Rules 2025, users must be told about these processors and must consent before their data reaches them (see Phase 5 of `docs/AUDIT_2026-10_AND_FIX_PROMPTS.md`).

**Full compliance is due 13 May 2027.**

| Processor | Enabled by | What it receives | What it never receives |
|---|---|---|---|
| **Groq** (default LLM; US) | `LLM_PROVIDER=groq`, `GROQ_API_KEY` | See "Groq and Gemini text calls" below | Name, email, phone, occupation, account id |
| **Google Gemini** (US / global) | `GEMINI_API_KEY` | The same text as Groq when it is the chat or plan provider. Food photos: re-encoded with no EXIF, at most 1600 px. Lab reports: the PDF or image the user uploads, with EXIF removed from images | Name or contact details from our database. A lab report PDF can still show the patient's name; tell users this before they upload. |
| **Hugging Face Inference** | `LLM_PROVIDER=huggingface` | The same text as Groq | Same as Groq |
| **LangSmith** (tracing) | `LANGSMITH_TRACING=true` | Request metadata. Prompt and response text only if `LANGSMITH_FULL_PAYLOADS=true` | Keep full payloads off in production |
| **Ollama / BioMistral** (local) | `LLM_PROVIDER=ollama` / `biomistral` | Stays on your own machine | Nothing leaves the server |
| **Meta WhatsApp Cloud API** (reminders; US / global) | `COMMUNICATION_PROVIDER=live`, `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` | The verified mobile number, first name and the template variables (meal name, supplement name), only with "Reminders" consent | Health profile, conditions, lab values |
| **MSG91** (SMS via TRAI DLT; India) | `COMMUNICATION_PROVIDER=live`, `MSG91_AUTH_KEY`, `SMS_DLT_TEMPLATES` | Same as WhatsApp, plus verification codes | Same as WhatsApp |

The embedding and reranking models (`sentence-transformers`, `cross-encoder`) run locally and receive no user data. They are downloaded from Hugging Face once, at install time.

## Groq and Gemini text calls

Each feature sends a different subset of the user's data:

- **Meal plans:** age, sex, height, weight, activity, goal, conditions, medicines, pregnancy, lab values, diet, allergies, cuisine and budget.
- **Chat:** the same profile without name or occupation, plus targets, today's intake, recent chat turns and the question.
- **Voice:** the transcript, plus the caller's diet, never-serve list and conditions.

## How we minimise what is sent

- **No identity in prompts.** Prompts never include the user's name, occupation, email, phone or account id.
- **Images are cleaned.** Food photos and photographed reports are re-encoded without EXIF metadata, which can hold GPS location, device and time.
- **Emergencies stay local.** Emergency and crisis messages are answered by fixed rules (`services/red_flags.py`) and are not sent to any model.
- **No secrets in logs.** API keys are sent in headers, never in URLs. Logs are filtered for key- and token-shaped strings.

## Configuration required before handling real patients

1. **Use paid or enterprise tiers whose terms exclude training on your data.** Free tiers (Gemini AI Studio's free tier in particular) may use inputs to improve the provider's models.
2. **Prefer India-region endpoints where they exist.** For example, Vertex AI in `asia-south1` (Mumbai) for Gemini. DPDP does not require data to stay in India, but users should be told where it goes.
3. **Sign a data processing agreement with each processor.** Record it here.
4. **Name a grievance officer** in the privacy notice.
5. **Keep LangSmith full-payload tracing off.**
6. **Disclose each processor in the consent notice.** Purposes are recorded per user in the `consents` table (Phase 5.2).

| Processor | Agreement signed | Tier | Region | Owner |
|---|---|---|---|---|
| Groq | ☐ | | | |
| Google | ☐ | | | |
| LangSmith | ☐ | | | |
| Meta (WhatsApp) | ☐ | | | |
| MSG91 | ☐ | | | |

## Messaging templates

Every WhatsApp and SMS message is one of the fixed templates in `backend/services/messaging.py`. Before going live:

1. Register each template on the DLT portal of your SMS operator (Jio, Airtel, Vi or BSNL) under your Principal Entity ID with the exact text, variables as `{#var#}`, and put the template ids in `SMS_DLT_TEMPLATES` (JSON, keyed by template name).
2. Submit the same templates to Meta for approval under the names in `TEMPLATES[...]["whatsapp"]`, in each language you use.
3. Set `WHATSAPP_APP_SECRET` and `WHATSAPP_VERIFY_TOKEN` and point the Meta webhook at `/api/webhooks/whatsapp`. Without the secret, the webhook refuses every request.
4. Run one reminder against a test number on each channel. The adapters have only been exercised against mock transports.
