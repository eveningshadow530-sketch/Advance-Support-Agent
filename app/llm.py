"""Optional LLM: native Gemini API by default, or an OpenAI-compatible endpoint (LLM_PROVIDER=openai). Every function returns None on any failure."""
import json
import os
import re
import time

import httpx

DEPARTMENTS = ["IT/Network", "HR", "Facilities", "Finance", "Admin"]
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_BASE = "https://api.openai.com/v1"
DEFAULT_MODEL = "gemini-2.5-flash"
BUDGET_SECS = 8.0  # total LLM budget for one complaint request
TOTAL_SECS = 8.0
PER_MODEL_SECS = 5.0
FALLBACK_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]
_last = {"success": None, "model": None}  # outcome of the most recent real call

TRIAGE_PROMPT = (
    "You triage office helpdesk complaints. Judge urgency 0-10 from business impact: the sender's role and "
    "seniority, how many people are blocked, time pressure (meetings, clients, deadlines), safety, revenue "
    "and security. Reply with JSON only, no prose: "
    '{"department": one of ["IT/Network","HR","Facilities","Finance","Admin"], '
    '"urgency": integer 0-10, "summary": one short sentence (max 20 words) summarising the problem, '
    '"suggested_fix": one short practical first step the employee can try themselves, '
    '"priority_reason": one short sentence explaining the urgency score, '
    '"role_tier": one of ["CEO","Director","Manager","Employee"]}. '
    "Set role_tier only when the sender's role is given as a guest role or is clearly stated in the "
    'complaint (e.g. "Chief Executive" -> CEO, "VP" or "Head of ..." -> Director); otherwise "Employee". '
)
def api_key() -> str:
    return os.environ.get("LLM_API_KEY", "").strip()


def provider() -> str:
    return "openai" if os.environ.get("LLM_PROVIDER", "").strip().lower() == "openai" else "gemini"


def model() -> str:
    return os.environ.get("LLM_MODEL") or (DEFAULT_MODEL if provider() == "gemini" else "gpt-4o-mini")


def _base() -> str:
    base = (os.environ.get("LLM_BASE_URL") or "").strip().rstrip("/")
    if provider() == "gemini":
        # an old OpenAI-compat URL (".../openai") does not work with the native API
        return base if base and "/openai" not in base else GEMINI_BASE
    return base or DEFAULT_BASE


def status() -> dict:
    return {"enabled": bool(api_key()), "model": model(), "success": _last["success"], "last_model": _last["model"]}


def _log(name, status_code, reason):
    print(f"[llm] {name} {status_code} {reason}", flush=True)


def _chat_openai(prompt: str, timeout: float, json_mode: bool, key: str):
    body = {"model": model(), "temperature": 0, "messages": [{"role": "user", "content": prompt}]}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    r = httpx.post(f"{_base()}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                   json=body, timeout=timeout)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def _models() -> list:
    """LLM_MODEL first (read at call time), then the fallbacks, without duplicates."""
    out = []
    for m in [os.environ.get("LLM_MODEL") or DEFAULT_MODEL] + FALLBACK_MODELS:
        if m and m not in out:
            out.append(m)
    return out
def _gemini_text(data: dict):
    parts = data["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts if not p.get("thought")) or None
def _chat_gemini(prompt: str, timeout: float, json_mode: bool, key: str, system: str | None):
    """Try each model in turn on 404/429/503/timeout, within `timeout` seconds in total."""
    end = time.monotonic() + min(timeout, TOTAL_SECS)
    gen = {"temperature": 0.2, "thinkingConfig": {"thinkingLevel": "low"}}
    if json_mode:
        gen["responseMimeType"] = "application/json"
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    headers = {"x-goog-api-key": key}
    for name in _models():
        left = end - time.monotonic()
        if left <= 0.5:
            break
        url = f"{_base()}/models/{name}:generateContent"
        try:
            r = httpx.post(url, headers=headers, json=body, timeout=min(left, PER_MODEL_SECS))
            if r.status_code == 400 and "thinkingConfig" in gen:  # model rejects thinkingConfig: retry once
                gen.pop("thinkingConfig")
                r = httpx.post(url, headers=headers, json=body, timeout=max(0.5, min(end - time.monotonic(), PER_MODEL_SECS)))
            if r.status_code in (404, 429, 503):
                _log(name, r.status_code, r.reason_phrase)
                continue
            r.raise_for_status()
            text = _gemini_text(r.json())
            if text:
                _last.update(success=True, model=name)
                return text
            _log(name, r.status_code, "empty reply")
        except httpx.HTTPStatusError as exc:
            _log(name, exc.response.status_code, exc.response.reason_phrase)
        except httpx.TimeoutException:
            _log(name, "n/a", "timeout")
        except Exception as exc:
            _log(name, "n/a", type(exc).__name__)
    _last.update(success=False)
    return None
def _chat(prompt: str, timeout: float, json_mode: bool = True, system: str | None = None):
    """Return the reply text, or None. Never logs the key."""
    key = api_key()
    if not key or timeout <= 0:
        return None
    try:
        if provider() == "gemini":
            return _chat_gemini(prompt, timeout, json_mode, key, system)
        text = _chat_openai(prompt, timeout, json_mode, key)
        _last.update(success=True, model=model())
        return text
    except httpx.HTTPStatusError as exc:
        _log(model(), exc.response.status_code, exc.response.reason_phrase)
    except Exception as exc:
        _log(model(), "n/a", type(exc).__name__)
    _last.update(success=False)
    return None
def _extract_json(content):
    if not content:
        return None
    try:
        return json.loads(content)
    except Exception:
        pass
    try:
        return json.loads(re.search(r"\{.*\}", content, re.S).group(0))
    except Exception:
        return None


def analyze(text: str, deadline: float | None = None, sender: str = "", guest_role: str | None = None):
    """One call: {"department","urgency","summary","suggested_fix","priority_reason"} or None."""
    deadline = deadline or time.monotonic() + BUDGET_SECS
    who = f"Sender role: {sender}. " if sender else ""
    if guest_role is not None:
        who = f"Sender is a guest (not in the employee directory). Stated role or title: {guest_role.strip() or 'not given'}. "
    data = _extract_json(_chat(TRIAGE_PROMPT + who + "Complaint: " + text, deadline - time.monotonic()))
    if not isinstance(data, dict) or data.get("department") not in DEPARTMENTS:
        return None
    try:
        urgency = int(data.get("urgency", 0))
    except (TypeError, ValueError):
        urgency = 0
    return {
        "department": data["department"],
        "urgency": urgency,
        "summary": str(data.get("summary") or "").strip(),
        "suggested_fix": str(data.get("suggested_fix") or "").strip(),
        "priority_reason": str(data.get("priority_reason") or "").strip()[:200],
        "role_tier": data.get("role_tier") if data.get("role_tier") in ("CEO", "Director", "Manager", "Employee") else None,
    }


def same_incident(text: str, candidates: list, deadline: float):
    """candidates: [{"id","title"}] (max 5). Return the matching id or None."""
    candidates = candidates[:5]
    if not candidates:
        return None
    listing = "\n".join(f'{c["id"]}: {c["title"]}' for c in candidates)
    prompt = ('Is this new helpdesk complaint the same underlying issue as one of the open incidents? '
              'Reply with JSON only: {"incident_id": <id from the list, or null>}.\n'
              f"Incidents:\n{listing}\nComplaint: {text}")
    data = _extract_json(_chat(prompt, deadline - time.monotonic()))
    try:
        found = int(data["incident_id"])
    except Exception:
        return None
    return found if found in {c["id"] for c in candidates} else None


def draft_reply(incident: dict, complaints: list):
    """Return a message to the affected people, or None."""
    lines = "\n".join(f"- {c['user_name']}: {c['text']}" for c in complaints[:10])
    prompt = (
        "Write a short, friendly status message (max 80 words, plain text, no subject line) from the "
        "IT/helpdesk team to the employees affected by this incident. Acknowledge the problem, say the "
        f"team is working on it, and include the suggested first step if useful.\nIncident: {incident['title']}\n"
        f"Department: {incident['department']}\nStatus: {incident['status']}\n"
        f"Suggested first step: {incident.get('suggested_fix') or 'none'}\nReports:\n{lines}"
    )
    out = _chat(prompt, BUDGET_SECS, json_mode=False)
    return out.strip() if out and out.strip() else None
