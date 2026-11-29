"""Optional OpenAI-compatible classifier. Returns None whenever it cannot help."""
import json
import os
import re

import httpx

DEPARTMENTS = ["IT/Network", "HR", "Facilities", "Finance", "Admin"]

PROMPT = (
    "You triage office helpdesk complaints. Reply with JSON only: "
    '{"department": one of ["IT/Network","HR","Facilities","Finance","Admin"], '
    '"urgency": integer 0-10}. Complaint: '
)


def classify(text: str):
    """Return {"department": str, "urgency": int} or None (no key, error, timeout, bad reply)."""
    key = os.environ.get("LLM_API_KEY")
    if not key:
        return None
    base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
    try:
        r = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": model,
                "temperature": 0,
                "messages": [{"role": "user", "content": PROMPT + text}],
            },
            timeout=10.0,
        )
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"]
        match = re.search(r"\{.*\}", content, re.S)
        data = json.loads(match.group(0))
        dept = data.get("department")
        if dept not in DEPARTMENTS:
            return None
        return {"department": dept, "urgency": int(data.get("urgency", 0))}
    except Exception:
        return None
