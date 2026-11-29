# Advance Support Agent

An AI helpdesk agent for a large office. Users submit complaints. The system
groups duplicates into incidents, prioritizes them by the submitter's rank plus
urgency, and routes each incident to a department. It works fully without an
LLM key; with a key it uses an OpenAI-compatible API for routing and urgency.

## Run locally (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest
uvicorn app.main:app --reload
```

Open http://localhost:8000. The database (`support.db`, or `DB_PATH`) is
created and seeded on first start.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DB_PATH` | `./support.db` | SQLite file |
| `LLM_API_KEY` | unset | Enables LLM classification. Unset means keyword fallback. |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | Any OpenAI-compatible endpoint |
| `LLM_MODEL` | `gpt-4o-mini` | Model name |

LLM calls time out after 10 seconds. On a missing key, error or timeout the
keyword fallback is used, and each complaint records `classified_by` as `llm` or `fallback`.

## Rules

- Priority = role weight (CEO 100, Director 60, Manager 30, Employee 10, Admin 10) + urgency 0-10.
  An incident's priority is the maximum over its complaints.
- Departments: IT/Network, HR, Facilities, Finance, Admin.
- A complaint joins an open or in-progress incident in the same department created
  in the last 24 hours when word Jaccard similarity is at least 0.25 against the
  incident title or any member complaint, or when both share a strong keyword
  (internet, wifi, network, email, printer, AC).

## API

- `GET /health`
- `GET /api/users`
- `POST /api/complaints` `{user_id, text}`
- `GET /api/incidents?department=&status=` (sorted by priority)
- `GET /api/incidents/{id}`
- `PATCH /api/incidents/{id}` `{status?, department?}` (header `X-Role: Admin`)
- `POST /api/demo/reset` (header `X-Role: Admin`)

The `X-Role` header is a demo stand-in for authentication. It is not secure;
add real auth before any production use.

## Deploy

Docker: `docker build -t support-agent . && docker run -p 8000:8000 support-agent`.

Render: push the repo, create a Blueprint from `render.yaml` (free Docker web
service, health check `/health`), and optionally set `LLM_API_KEY`. The free
tier has an ephemeral disk, so data resets on redeploy or restart. The seed
runs again automatically.

## Demo script

1. Open the dashboard. The queue shows the CEO's boardroom AC complaint on top,
   one IT/Network incident with 4 affected users (four "internet is down"
   complaints merged), and one HR leave incident.
2. Submit "wifi is not working" as another employee. It joins the IT incident (5 affected).
3. Tick "Act as Admin", change an incident's status or department, or press Reset Demo.
