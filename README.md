# Personal Digital Twin (PS 1.6)

Autonomous Calendar & Auto-Reply Agent built with **Python**, **Streamlit**, **Google Calendar API (OAuth2)**, and **AI API (Gemini / OpenAI with deterministic fallback)**.

## 8-Step Agent Workflow

1. **Set up rules (`src/models.py`, Tab 4):** Configure working hours, deep-work blocks, buffer minutes, priority contacts whitelist, and reply tone.
2. **Receive a message (`app.py`, Tab 1):** Paste an incoming email/message or load one of the 4 hackathon demo scenarios.
3. **Sort it (`src/ai_triage.py`):** AI classifies category (`routine_query`, `meeting_request`, `reschedule_request`, `high_stakes`, `unknown_or_spam`), urgency, and sensitive topics.
4. **Check the calendar (`src/calendar_service.py`, `src/negotiation.py`):** Evaluates requested times against existing events, buffers, working hours, and deep-work blocks.
5. **Suggest an action (`src/negotiation.py`, `src/ai_triage.py`):** Finds conflict-free slots or reschedules lower-priority flexible tasks, and drafts a tone-matched reply.
6. **Apply guardrails (`src/guardrails.py`):** Checks sender whitelist, auto-booking permissions, confidence score, and sensitive-keyword gates.
7. **Act or ask (`src/agent.py`, Tab 2):** Auto-executes compliant actions or pauses them in the Approval Queue for 1-click owner confirmation.
8. **Record what happened (`src/storage.py`, Tab 5):** Logs every decision, calendar diff, reply, and rule reasoning into SQLite (`data/audit.db`).

## Quick Start

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
streamlit run app.py
```

## Optional: Enable Live AI & Google Calendar OAuth

1. **AI API:** Add `GEMINI_API_KEY` (or `OPENAI_API_KEY`) to `.env`. Without an API key, the app runs smoothly in built-in heuristic mode.
2. **Google Calendar OAuth:**
   - Enable **Google Calendar API** in Google Cloud Console.
   - Create **OAuth 2.0 Client ID → Desktop app** and download the file as `credentials.json` in the project root.
   - Switch **Calendar Backend** in the sidebar to `Google Calendar (Live OAuth)` and click **Authorize / Test Google Calendar**.

## Suggested Team Division (3–4 Members)

- **Person 1 — Calendar & Rules Engine:** `src/negotiation.py`, `src/calendar_service.py` (Google OAuth + slot conflict math)
- **Person 2 — AI Triage & Guardrails:** `src/ai_triage.py`, `src/guardrails.py` (prompts, `.env` keys, safety rules)
- **Person 3 — Agent Orchestrator & Storage:** `src/agent.py`, `src/storage.py`, `tests/test_workflow.py`
- **Person 4 — Streamlit UI & Demo Pitch:** `app.py`, `src/sample_data.py`, slides & live demo script
