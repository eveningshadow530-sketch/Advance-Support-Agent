# Advance Support Agent

An AI helpdesk agent for a large office. Employees submit complaints. The system
triages each one with one LLM call (Google Gemini by default), groups duplicates
into incidents, prioritizes them, and routes each incident to a department. It
works fully without an LLM key by falling back to keyword rules.

Two pages:

- `/` Employee portal: submit a complaint, see the AI analysis, track "My requests".
- `/admin` Admin console: KPIs, priority queue, incident drawer, AI draft reply, Reset Demo.

## Run locally (Windows PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest
uvicorn app.main:app --reload
```
Open http://localhost:8000. The database (`support.db`, or `DB_PATH`) is
created, migrated and seeded on first start.

## Configuration
Set variables in the environment or in a `.env` file at the project root
(copy `.env.example`; `.env` is git-ignored).

| Variable | Default | Purpose |
|---|---|---|
| `DB_PATH` | `./support.db` | SQLite file |
| `LLM_API_KEY` | unset | Enables the LLM. Unset means keyword fallback. |
| `LLM_PROVIDER` | `gemini` | `gemini` (native `generateContent` API) or `openai` (any OpenAI-compatible `/chat/completions` endpoint) |
| `LLM_BASE_URL` | gemini: `https://generativelanguage.googleapis.com/v1beta`; openai: `https://api.openai.com/v1` | Endpoint base. A value containing `/openai` is ignored for the gemini provider |
| `LLM_MODEL` | gemini: `gemini-2.5-flash`; openai: `gpt-4o-mini` | Model name |

Each complaint makes one LLM call returning `{department, urgency, summary, suggested_fix}`.
The whole triage (including the optional "same issue as an open incident?" check, max 5
candidates) has a 10 second budget. On a missing key, error or timeout the keyword
fallback supplies department, urgency, a default summary and a default tip. Each complaint
records `classified_by` (`llm` or `fallback`) and `triage_ms`. The key is never logged.

## Rules
- Priority = role weight (CEO 100, Director 60, Manager 30, Employee 10, Admin 10) + urgency 0-10
  + min(affected_count - 1, 5) * 4. A non-CEO incident is capped at 99, so a CEO complaint stays on top.
  An incident uses the best role + urgency among its complaints.
- Departments: IT/Network, HR, Facilities, Finance, Admin.
- A complaint joins an open or in-progress incident in the same department created
  in the last 24 hours when word Jaccard similarity is at least 0.25 against the
  incident title or any member complaint, or when both share a strong keyword
  (internet, wifi, network, email, printer, AC). With the LLM on, an unmatched complaint
  is also checked against up to 5 open incidents of that department.

## API
- `GET /health`
- `GET /api/ai/status` `{enabled, model}`
- `GET /api/stats` KPIs
- `GET /api/users`
- `GET /api/users/{id}/complaints`
- `POST /api/complaints` `{user_id, text}` returns `{complaint, incident, merged}`
- `GET /api/incidents?department=&status=` (sorted by priority)
- `GET /api/incidents/{id}`
- `PATCH /api/incidents/{id}` `{status?, department?}` (header `X-Role: Admin`)
- `POST /api/incidents/{id}/draft-reply` AI message to the affected people (template fallback)
- `POST /api/demo/reset` (header `X-Role: Admin`)

The `X-Role` header is a demo stand-in for authentication. It is not secure;
add real auth before any production use.

## Deploy
Docker: `docker build -t support-agent . && docker run -p 8000:8000 support-agent`.
Render: push the repo, create a Blueprint from `render.yaml` (free Docker web
service, health check `/health`), and set `LLM_API_KEY`. The free
tier has an ephemeral disk, so data resets on redeploy or restart. The seed
runs again automatically.

## Demo script
1. Open `/admin`. The queue shows the CEO's boardroom AC complaint on top, one
   IT/Network incident with 4 affected users, and one HR leave incident.
2. Open `/` and submit "wifi is not working" as another employee. The AI card shows
   department, urgency, summary and a first fix, and the complaint joins the IT incident.
3. Back on `/admin` (auto-refreshes every 5s) click the incident, change its status,
   or press "Draft reply with AI".
