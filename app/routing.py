import re

from . import llm
from .priority import clamp_urgency, keyword_urgency

# Order matters: first matching department wins.
KEYWORD_MAP = [
    ("IT/Network", ["internet", "wifi", "network", "laptop", "email"]),
    ("HR", ["salary", "leave", "harassment", "policy"]),
    ("Facilities", ["ac", "light", "chair", "cleaning", "parking"]),
    ("Finance", ["invoice", "reimbursement", "payment"]),
]


def fallback_department(text: str) -> str:
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    for dept, kws in KEYWORD_MAP:
        if any(k in words for k in kws):
            return dept
    return "Admin"


def classify_complaint(text: str):
    """Return (department, urgency, classified_by). LLM first, keyword fallback otherwise."""
    result = llm.classify(text)
    if result:
        return result["department"], clamp_urgency(result["urgency"]), "llm"
    return fallback_department(text), keyword_urgency(text), "fallback"
