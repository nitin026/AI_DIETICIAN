# AI Dietitian

Personalized Indian nutrition planning assistant powered by FastAPI, a dependency-free vanilla JavaScript frontend, hosted or local LLMs, and RAG over ICMR-NIN dietary guidelines.

[![FastAPI](https://img.shields.io/badge/FastAPI-0.111.0-009688)](https://fastapi.tiangolo.com/)
[![Vanilla JS](https://img.shields.io/badge/Frontend-Vanilla%20JS-f7df1e)](https://developer.mozilla.org/en-US/docs/Web/JavaScript)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue)](https://www.python.org/)
[![RAG](https://img.shields.io/badge/RAG-FAISS%20%2B%20ICMR--NIN-orange)](https://www.nin.res.in/)

> **Medical disclaimer:** AI Dietitian is an informational assistant only. It is not a substitute for professional medical advice, diagnosis, or treatment. Always consult a qualified healthcare provider before making dietary or medication-related changes.

> **Nutrient targets are derived, not looked up.** Every micronutrient is
> computed from the user's own age, sex, weight, energy requirement, diet type,
> life stage, conditions and medications using ICMR-NIN 2020, FAO/WHO and IOM
> methods, and each number carries its formula and citation. See
> [CHANGES.md](CHANGES.md) for the derivations and the seven nutrients that were
> removed for lacking any published method.

## Overview

AI Dietitian helps users build a personalized nutrition plan from their health profile, food preferences, pantry ingredients, budget, cooking skill, and regional Indian cuisine preference. The app computes daily nutrition targets, retrieves relevant dietary guideline context, generates a 7-day meal plan, validates pantry coverage, creates a grocery list, and provides a contextual AI nutrition coach.

The project is designed as a local-first prototype with clear API boundaries:

- **Frontend:** Vanilla JavaScript ES modules (no framework, no build step), served as static files
- **Backend:** FastAPI service with Pydantic request and response contracts
- **LLM layer:** Groq, Gemini, HuggingFace, Ollama, or BioMistral through a unified service
- **RAG layer:** FAISS vector store built from the ICMR-NIN dietary guidelines PDF
- **Persistence:** SQLite database via SQLAlchemy for chat history, feedback, adherence logs, reminders, and profile context

## Key Features

- Personalized calorie, macro, hydration, and micronutrient targets
- Disease-aware nutrition adjustments for conditions such as diabetes, hypertension, anemia, thyroid issues, CKD, obesity, and osteoporosis
- Medication and food-interaction warning support
- 7-day Indian meal planning with breakfast, snacks, lunch, and dinner
- Regional cuisine, diet type, budget, cooking skill, allergies, likes, dislikes, and pantry-aware planning
- Grocery list generation with category grouping and estimated INR cost
- AI coach chat grounded in profile, meal plan, feedback, adherence history, and guideline context
- Meal feedback memory to improve future recommendations
- Adherence tracking for meals, hydration, sleep, weight, mood, and digestion
- Analytics dashboard with nutrient adequacy, adherence risk, and health score
- Reminder storage API for meal, hydration, supplement, grocery, and adherence reminders
- JSON and PDF export support from the web app

## Architecture

```text
User
  |
  v
Static Frontend  -  vanilla JS/HTML/CSS (localhost:8501)
  |
  | REST API
  v
FastAPI Backend (localhost:8000)
  |
  |-- Nutrition services: BMR, TDEE, macro and micronutrient targets
  |-- RAG retriever: FAISS vector store over ICMR-NIN PDF
  |-- Agents: clinical analysis, meal planning, ingredients, grocery list
  |-- Personalization: feedback memory, adherence summary, analytics
  |-- Storage: SQLAlchemy (SQLite in dev, PostgreSQL in production)
  |
  v
LLM Providers
  |-- Groq
  |-- Gemini
  |-- HuggingFace Router
  |-- Ollama / BioMistral
```

## Project Structure

```text
AI_Nutrient_2/
|-- backend/
|   |-- main.py                    # FastAPI app, middleware, routers, health checks
|   |-- config.py                  # Environment-backed application settings
|   |-- agents/                    # Clinical, meal planning, ingredient, grocery agents
|   |-- models/                    # Pydantic request and response schemas
|   |-- prompts/                   # LLM prompts for chat, nutrients, meals, substitutions
|   |-- rag/                       # PDF ingestion and vector retrieval
|   |-- routers/                   # API route modules
|   |-- services/                  # LLM, nutrition, storage, personalization, safety services
|   |-- utils/                     # Logging, validators, helper calculations
|   `-- requirements.txt
|-- frontend/
|   |-- index.html                 # App shell (hero, sidebar, content mount)
|   |-- assets/css/custom_theme.css
|   `-- src/
|       |-- main.js                # Orchestrator: sidebar nav + step rendering
|       |-- api.js                 # fetch helpers, timeouts, toast error handling
|       |-- state.js               # Shared in-memory app state
|       |-- session.js             # Per-browser UUID identity (localStorage)
|       |-- toast.js               # Non-blocking notifications (replaces alert)
|       `-- steps/                 # step1-profile.js … step11-observability.js
|-- data/
|   |-- Dietary_Guidelines_ICMR_NIN.pdf
|   |-- app_state.json             # Local application state
|   `-- example_responses.json
|-- alembic/                       # Database migrations (env.py + versions/)
|-- alembic.ini
|-- docs/
|   `-- PROCESSORS.md              # Third parties that receive data, and what
|-- rag/
|   `-- vector_store/              # FAISS index files
|-- logs/
|   `-- app.log
|-- requirements.txt
`-- README.md
```

## Quick Start

### 1. Create and activate a virtual environment

```bash
python -m venv .venv
.venv\Scripts\activate
```

On macOS or Linux:

```bash
python -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

You can also install from the backend-specific file:

```bash
pip install -r backend/requirements.txt
```

### 3. Configure environment variables

Create a `.env` file in the project root. Example:

```env
LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b

GEMINI_API_KEY=
GEMINI_MODEL=gemini-2.5-flash

HF_API_TOKEN=
HF_MODEL_ID=mistralai/Mistral-7B-Instruct-v0.3

OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=llama3.1
BIOMISTRAL_BASE_URL=http://localhost:11434
BIOMISTRAL_MODEL_ID=m/biomistral

VECTOR_STORE_TYPE=faiss
VECTOR_STORE_PATH=./rag/vector_store
PDF_PATH=./data/Dietary_Guidelines_ICMR_NIN.pdf
TOP_K_RETRIEVAL=5

BACKEND_URL=http://localhost:8000
```

Do not commit real API keys. Keep secrets in your local `.env` file or deployment secret manager.

### 4. Add the guideline PDF

Place the ICMR-NIN dietary guidelines PDF at:

```text
data/Dietary_Guidelines_ICMR_NIN.pdf
```

### 5. Build the vector store

Run this once after adding or changing the guideline PDF:

```bash
python -m backend.rag.ingest
```

This writes two indexes into `rag/vector_store/`: `index.faiss` (dense) and
`bm25.pkl` (sparse). Retrieval uses both and reranks the combined candidates,
so a build that produces only one leaves the system answering from a weaker
set of passages. The command exits non-zero if either is missing — check it,
because the usual cause is no network access to download the embedding model,
which fails long after the PDF has been read successfully.

`GET /health` reports `retrieval.status` as `ok`, `degraded` or `unavailable`,
and `degraded_components` includes `retrieval` whenever an arm is down.

### 6. Start the backend

```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

API documentation will be available at:

```text
http://localhost:8000/docs
```

### 7. Open the frontend

The frontend is a plain HTML/CSS/JavaScript app using native ES modules - no
Streamlit, no npm install, no build step. **The backend already serves it**, so
there is usually nothing to start:

```text
http://localhost:8000
```

Opening `index.html` from the filesystem will not work: browsers block ES-module
imports and `fetch` on the `file:` scheme.

#### Serving it separately (optional)

If you would rather serve the frontend yourself - a live-reload server, say -
run any static server on port 8501:

```bash
python -m http.server 8501 --directory frontend
# or: npx serve frontend -l 8501
# or: php -S localhost:8501 -t frontend
```

The app detects that it is not on port 8000 and calls the API at
`http://localhost:8000` instead.

**This is a second origin, which matters for the session.** The login is carried
by an `HttpOnly` cookie, and a browser only sends that cookie to an origin the
API has allowed with credentials. `http://localhost:8501` and
`http://127.0.0.1:8501` are in the default `CORS_ALLOW_ORIGINS` for exactly this
reason; serve the frontend from any other port and add it there, or a page
reload will silently sign you out.

**Use `localhost`, not your LAN IP.** Microphone capture in the AI Coach step
requires a *secure context* - `https://`, or `http://` on `localhost` /
`127.0.0.1`. Served from `http://192.168.x.x:8501` the browser hides
`navigator.mediaDevices` entirely; the app detects this, disables the mic button
and explains why, but voice input will not work. To use voice from another
device on your network, put the frontend behind HTTPS (Caddy, `mkcert`, or a
tunnel such as `cloudflared` / `ngrok`).

The backend must be running on port 8000 first - the frontend calls it directly
at `http://localhost:8000` (`BASE_URL` in `frontend/src/api.js`). If you host the
backend elsewhere, change that constant and add your frontend origin to the CORS
allowlist in `backend/main.py`.

### 8. Run the test suite

```bash
pip install pytest
pytest tests/ -v
```

53 tests validate the micronutrient derivations. The important one asserts that
reference Indian adults receive the *published* ICMR-NIN 2020 RDA — that anchor
is what makes the scaling for everyone else meaningful. Run this after any edit
to `backend/services/micronutrient_models.py`.

### Browser support for voice

Voice input uses the Web Speech API where available and falls back to recording
audio and posting it to `/api/voice/transcribe`.

| Browser | Dictation | Spoken replies |
|---|---|---|
| Chrome / Edge desktop | Web Speech | Yes |
| Chrome Android | Web Speech | Yes |
| Safari iOS 14.5+ | Web Speech | Yes |
| Firefox | Server fallback | Yes |

Serve the frontend over `http://localhost` or HTTPS — browsers block microphone
access on other plain-HTTP origins.

Set the voice language with the EN / हिन्दी picker. It uses `en-IN` rather than
`en-US`, which recognises Indian-accented English considerably better.


## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | API welcome response and disclaimer |
| `GET` | `/health` | Service health and active model information |
| `POST` | `/predict-nutrients` | Compute personalized nutrient targets |
| `POST` | `/generate-meal-plan` | Generate a 7-day meal plan (blocking) |
| `POST` | `/generate-meal-plan/async` | Start generation in the background; returns `job_id` |
| `GET` | `/generate-meal-plan/jobs/{job_id}` | Poll a background job; returns the plan when `status=completed` |
| `DELETE` | `/generate-meal-plan/jobs/{job_id}` | Cancel a running generation job |
| `POST` | `/validate-ingredients` | Validate pantry ingredients and suggest substitutions |
| `POST` | `/generate-grocery-list` | Generate a weekly grocery list with estimated costs |
| `POST` | `/chat` | Context-aware AI nutrition coach response |
| `POST` | `/chat/stream` | Streaming AI nutrition coach response |
| `GET` | `/chat/history/{user_id}` | Fetch stored chat history |
| `POST` | `/feedback` | Save meal feedback and preference signals |
| `GET` | `/feedback/{user_id}` | Fetch meal feedback history |
| `POST` | `/adherence` | Save adherence, hydration, sleep, mood, digestion, and weight log |
| `GET` | `/adherence/{user_id}` | Fetch adherence logs and summary |
| `POST` | `/analytics` | Generate nutrient adequacy, adherence, and health insights |
| `POST` | `/reminders` | Store reminder or notification configuration |
| `GET` | `/reminders/{user_id}` | Fetch stored reminders |
| `POST` | `/api/chat-image/log-adherence` | Log structured visual meal adherence from food photos |

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `LLM_PROVIDER` | `groq` | Primary provider: `groq`, `gemini`, `huggingface`, `ollama`, or `biomistral` |
| `GROQ_API_KEY` | empty | Groq API key |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq chat model |
| `GEMINI_API_KEY` | empty | Google AI Studio API key |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model |
| `HF_API_TOKEN` | empty | HuggingFace token |
| `HF_MODEL_ID` | `mistralai/Mistral-7B-Instruct-v0.3` | HuggingFace Router model |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama server URL |
| `OLLAMA_MODEL` | `llama3.1` | Local Ollama model |
| `BIOMISTRAL_BASE_URL` | `http://localhost:11434` | BioMistral/Ollama-compatible server URL |
| `BIOMISTRAL_MODEL_ID` | `m/biomistral` | BioMistral model name |
| `VECTOR_STORE_TYPE` | `faiss` | Vector store type |
| `VECTOR_STORE_PATH` | `./rag/vector_store` | Vector index directory |
| `PDF_PATH` | `./data/Dietary_Guidelines_ICMR_NIN.pdf` | Source guideline PDF path |
| `TOP_K_RETRIEVAL` | `5` | Number of retrieved guideline chunks |
| `LLM_TIMEOUT_SECONDS` | `120` | LLM request timeout |
| `LLM_MAX_RETRIES` | `3` | Retry count for transient LLM failures |
| `BACKEND_URL` | `http://localhost:8000` | Backend base URL (see also `BASE_URL` in `frontend/src/api.js`) |
| `DATABASE_URL` | `sqlite:///./data/dietitian.db` | SQLite for dev; `postgresql+psycopg://…` for production |
| `DB_POOL_SIZE` | `5` | PostgreSQL connection pool size (ignored on SQLite) |
| `DB_MAX_OVERFLOW` | `10` | PostgreSQL overflow connections |
| `DB_ECHO` | `false` | Log every SQL statement |
| `MEAL_PLAN_CONCURRENCY` | `3` | Days generated in parallel. `7` = fastest, `1` = old sequential behaviour |

Task-specific provider overrides are also supported through variables such as `MEAL_PLAN_LLM_PROVIDER`, `CHAT_LLM_PROVIDER`, and corresponding fallback variables such as `MEAL_PLAN_FALLBACK_LLM_PROVIDER`.

## App Workflow

1. **Health Profile:** Age, gender, height, weight, activity, occupation, medical conditions, medications, and addiction frequency.
2. **Preferences and Pantry:** Diet type, regional cuisine, allergies, likes, dislikes, budget, cooking skill, and available pantry items.
3. **Nutrient Analysis:** BMR, TDEE, macro targets, micronutrients, disease notes, interaction warnings, and guideline references.
4. **Meal Plan:** 7-day Indian meal plan with recipes, macro breakdown, estimated cost, and meal feedback capture.
5. **Grocery List:** Weekly shopping list grouped by category with estimated total cost.
6. **AI Coach Chat:** Personalized chat for substitutions, budget changes, sodium reduction, high-protein options, and explanations.
7. **Adherence Calendar:** Meal completion, hydration, sleep, weight, mood, digestion, and notes.
8. **Health Insights:** Nutrient adequacy, adherence risk, health score, and improvement suggestions.

## Data and Persistence

Runtime data is stored through SQLAlchemy. The default `DATABASE_URL` points at a
local SQLite file (`data/dietitian.db`); set it to a PostgreSQL URL in production
and nothing else changes. Tables cover:

- profiles
- chat messages
- meal feedback
- adherence logs
- reminders and notifications

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | FastAPI, Pydantic v2, Uvicorn |
| Frontend | Vanilla JavaScript (ES modules), HTML, CSS, Plotly (CDN) |
| LLM Providers | Groq, Gemini, HuggingFace Router, Ollama, BioMistral |
| RAG | LangChain, SentenceTransformers, FAISS |
| Data Processing | pandas, NumPy, pypdf |
| Storage | SQLAlchemy 2.x - SQLite (dev) / PostgreSQL (prod), Alembic migrations |
| Logging | Loguru |


## Demo

This project has been extended from a nutrition planner into a clinic communication workflow demo: an AI Dietitian Communication Assistant for Indian clinics. It demonstrates how programmable messaging, voice workflows, patient replies, reminders, risk escalation, and observability can support real patient follow-up.

### Demo Story

1. Create an automated meal, hydration, supplement, adherence, or follow-up reminder.
2. Dispatch active reminders through the mock SMS/WhatsApp/voice communication layer.
3. Simulate a patient reply such as `1`, `2`, `3`, `doctor call`, or `severe dizziness`.
4. Let the system classify intent, risk, and recommended action.
5. Use the voice assistant demo to simulate a transcribed phone call.
6. Review the Doctor Dashboard for adherence, high-risk alerts, and suggested next action.
7. Review Observability for reply rate, delivery success, channel usage, risk distribution, and demo readiness.

### Communication Features

- Mock SMS, WhatsApp, voice, and in-app message provider
- Outbound reminders and inbound reply handling
- Intent detection for completed, skipped, alternative requested, callback requested, reminder requested, and medical risk
- Automatic adherence logging from simple patient replies
- Voice assistant endpoint for transcript-based nutrition follow-up demos
- Doctor/dietitian dashboard with risk alerts and suggested actions
- Observability dashboard with communication KPIs, channel breakdowns, intent distribution, and operational alerts


### Communication Provider Adapter

The communication workflow uses a provider adapter boundary:

- `MockCommunicationProvider` keeps the demo local and deterministic.
- `ReadyProvider` preserves the delivery contract for a future real Plivo integration.
- The rest of the application calls `send_message(...)` and does not need to know which provider is active.

Relevant environment variables:

```env

```

Provider status is exposed through:

```text
GET /api/communications/provider/status
```

This keeps the project interview-safe because no paid communication API or real patient phone number is required for the demo, while still showing the engineering boundary needed for production provider integration.

### Interview-Relevant API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/communications/send-reminder` | Send and log a mock SMS/WhatsApp/voice/in-app message |
| `POST` | `/api/communications/inbound-reply` | Simulate inbound patient reply and classify intent/risk |
| `GET` | `/api/communications/history/{user_id}` | Fetch patient communication timeline |
| `GET` | `/api/communications/metrics` | Fetch communication metrics |
| `GET` | `/api/communications/provider/status` | Check active communication provider adapter |
| `POST` | `/reminders/dispatch-active` | Dispatch active reminders through the communication layer |
| `POST` | `/api/voice/assistant` | Run transcript-based voice assistant intent/risk workflow |
| `GET` | `/api/clinic/patient/{user_id}` | Doctor/dietitian patient dashboard summary |
| `GET` | `/api/observability/snapshot` | Operational observability snapshot |

### Why This Aligns With Communication Platform Work

The communication layer is intentionally provider-agnostic. The current `mock` provider stores messages locally for demo safety, but the architecture can be adapted to a real programmable communications provider by replacing the send/receive adapter while keeping the API contract, dashboard, observability, and patient workflows intact.

## Database and Migrations

### Choosing a backend

Both backends are driven by a single environment variable. `backend/services/database.py`
inspects the URL and configures the engine accordingly, so no code changes are needed.

```env
# Local development (default)
DATABASE_URL=sqlite:///./data/dietitian.db

# Production
DATABASE_URL=postgresql+psycopg://dietitian:secret@localhost:5432/dietitian
```

`postgres://` URLs (Heroku, Render, Railway) are rewritten automatically, and the
driver is pinned to `psycopg` 3 when installed, falling back to `psycopg2`.

| | SQLite | PostgreSQL |
|---|---|---|
| `check_same_thread=False` | applied - required for FastAPI's threadpool | not applicable |
| Pooling | single file handle, `StaticPool` for `:memory:` | `pool_pre_ping`, `pool_size`, `pool_recycle=1800` |
| Concurrency | one writer at a time; WAL + `busy_timeout=30000` reduce lock errors | real MVCC, many concurrent writers |
| Schema | `create_all()` on startup until Alembic takes over | Alembic only |

Install the PostgreSQL driver in production (it is commented out in `requirements.txt`
so local SQLite installs stay light):

```bash
pip install "psycopg[binary]==3.2.1"
```

### Alembic in five commands

Alembic config lives at `alembic.ini`, with `alembic/env.py` importing the URL and
metadata from the app itself - so migrations always target the same database the
API does, and no credentials sit in version control.

```bash
# 1. Install (already in requirements.txt)
pip install alembic

# 2. Create the first migration from the existing models.
#    --autogenerate diffs backend/models/db_models.py against the live database.
alembic revision --autogenerate -m "initial schema"

# 3. Read the generated file in alembic/versions/ before running it.
#    Autogenerate is a first draft, not an oracle: it does not detect table or
#    column renames (it emits drop + create, which loses data) and it ignores
#    CHECK constraints and most server defaults.

# 4. Apply it
alembic upgrade head

# 5. Roll back one revision if needed
alembic downgrade -1
```

Useful extras:

```bash
alembic current                 # which revision is this database on?
alembic history --verbose       # full revision graph
alembic upgrade head --sql      # print SQL instead of executing (DBA review)
alembic stamp head              # mark an already-correct schema as migrated
```

### Adopting Alembic on a database that already exists

Your dev SQLite file already has tables from `create_all()`. Do not let Alembic
try to create them again:

```bash
alembic revision --autogenerate -m "initial schema"
alembic stamp head        # record the revision WITHOUT re-running it
```

From then on `init_db()` detects the `alembic_version` table and stops calling
`create_all()`, so migrations are the single source of truth. On PostgreSQL,
`create_all()` never runs at all - `alembic upgrade head` belongs in your deploy
step, before the app starts:

```bash
alembic upgrade head && uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

### Day-to-day workflow

1. Edit a model in `backend/models/db_models.py`.
2. `alembic revision --autogenerate -m "add hba1c to profiles"`.
3. Read the generated migration; fix renames by hand (`op.alter_column(..., new_column_name=...)`).
4. `alembic upgrade head` locally, verify, then commit the migration alongside the model change.

SQLite cannot `ALTER` most things, so `env.py` sets `render_as_batch=True`:
Alembic rebuilds the table transparently. That is why migrations authored against
SQLite still apply cleanly to PostgreSQL.

## Sessions and User Identity

There is no login. Instead, `frontend/src/session.js` mints a UUID on first load,
stores it in `localStorage` under `aiDietitian.userId`, and `frontend/src/api.js`
sends it with every request - in the JSON body as `user_id` and as an `X-User-Id`
header for file uploads and GET reads. Two people using the same backend now get
separate profiles, meal plans, adherence logs and chat history.

The old shared `demo-user` default is gone: `backend/deps.py` rejects it (and
other well-known placeholders) with a 422, so a stale client cannot quietly write
into a single global bucket again.

This is *identity*, not *authentication* - the client asserts who it is and the
server believes it. That is the correct trade-off for an anonymous prototype and
it fixes the actual data-corruption bug. When you need real accounts, replace the
body of `current_user_id` in `backend/deps.py` with a signed-cookie or JWT lookup;
no router signature changes.

Handy during development:

```js
// Browser console
localStorage.getItem('aiDietitian.userId');   // read your id
localStorage.removeItem('aiDietitian.userId') // start a fresh "user"
```

Appending `?uid=<uuid>` to the frontend URL adopts an existing id - useful for
moving a session to another device, or opening a specific user in the doctor
dashboard.

## Long-Running Meal-Plan Generation

Generating seven days used to run strictly sequentially, so the endpoint could
hold a connection open for minutes. Two changes fix that:

1. **Parallel days.** `MealPlannerAgent.generate` now runs days in waves of
   `MEAL_PLAN_CONCURRENCY` (default 3) through `asyncio.gather`. Waves rather
   than one flat gather because each day is prompted with the dishes already
   used - that is what keeps the week varied. Days inside a wave cannot see each
   other; every wave sees all earlier ones. Set `MEAL_PLAN_CONCURRENCY=7` for a
   single wave (fastest, slightly more repetition) or `1` to restore the old
   behaviour. The semaphore doubles as rate-limit protection for Groq/Gemini
   free tiers.
2. **Background jobs.** `POST /generate-meal-plan/async` returns a `job_id`
   immediately; the frontend polls `GET /generate-meal-plan/jobs/{job_id}` and
   renders live progress ("Generating day 4 of 7"). The blocking
   `POST /generate-meal-plan` still works for scripts and curl.

The job store (`backend/services/job_service.py`) is an in-process dict of
`asyncio.Task`s. That is deliberate: for one FastAPI process it is the right size,
and it exposes the same submit/poll shape Celery would. **It does not survive a
restart and does not work across `--workers > 1`** - a poll can land on a worker
that never saw the job. Before scaling out, back the store with Redis or move to
Celery/RQ/arq; only that one file changes. FastAPI's own `BackgroundTasks` is not
an option here, since it gives you no handle to poll.

## Production Notes

- Replace permissive CORS settings with explicit frontend origins before production deployment.
- Move API keys out of source code and into environment variables or a secret manager.
- Add authentication and authorization before storing real user health data.
- Review all medical and nutrition guidance with qualified professionals before public use.
- Add automated tests for API contracts, nutrition calculations, and agent output validation.
- Switch `DATABASE_URL` to PostgreSQL and run `alembic upgrade head` in the deploy step.
- Serve the frontend over HTTPS so microphone capture works outside localhost.
- Back the meal-plan job store with Redis (or Celery) before running more than one worker.
- Replace the localStorage session id with signed sessions once accounts exist.


## Author

Built by *Nitin Tiwari and Akshita Bhansali* as an AI-assisted Indian nutrition planning project.
