import re

from . import llm
from .priority import clamp_urgency, keyword_analysis

# Order matters: first matching department wins.
KEYWORD_MAP = [
    ("IT/Network", ["internet", "wifi", "network", "laptop", "email"]),
    ("HR", ["salary", "leave", "harassment", "policy"]),
    ("Facilities", ["ac", "light", "chair", "cleaning", "parking"]),
    ("Finance", ["invoice", "reimbursement", "payment"]),
]

DEFAULT_TIPS = {
    "IT/Network": "Restart your device, reconnect to the network, and check whether colleagues nearby have the same problem.",
    "HR": "Check the HR policy portal for this topic and keep any related documents ready for the HR team.",
    "Facilities": "Note the exact location and time, and move to another area if you can while Facilities is on the way.",
    "Finance": "Have the invoice or payment reference ready so Finance can trace it quickly.",
    "Admin": "Add any details you have (who, where, when) so the admin team can act without calling you back.",
}


def fallback_department(text: str) -> str:
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    for dept, kws in KEYWORD_MAP:
        if any(k in words for k in kws):
            return dept
    return "Admin"


def default_summary(text: str) -> str:
    one = " ".join(text.split())
    return one if len(one) <= 120 else one[:117].rstrip() + "..."


def analyze_complaint(text: str, deadline: float | None = None, sender: str = "",
                      guest_role: str | None = None) -> dict:
    """LLM first (one call), keyword fallback otherwise.
    Returns {department, urgency, summary, suggested_fix, classified_by}."""
    result = llm.analyze(text, deadline, sender, guest_role)
    if result:
        dept = result["department"]
        return {
            "department": dept,
            "urgency": clamp_urgency(result["urgency"]),
            "summary": result["summary"] or default_summary(text),
            "suggested_fix": result["suggested_fix"] or DEFAULT_TIPS[dept],
            "priority_reason": result["priority_reason"] or keyword_analysis(text)[1],
            "classified_by": "llm",
            "role_tier": result.get("role_tier"),
        }
    dept = fallback_department(text)
    urgency, reason = keyword_analysis(text)
    return {
        "department": dept,
        "urgency": urgency,
        "priority_reason": reason,
        "summary": default_summary(text),
        "suggested_fix": DEFAULT_TIPS[dept],
        "classified_by": "fallback",
        "role_tier": None,
    }


def classify_complaint(text: str):
    """Return (department, urgency, classified_by)."""
    r = analyze_complaint(text)
    return r["department"], r["urgency"], r["classified_by"]
