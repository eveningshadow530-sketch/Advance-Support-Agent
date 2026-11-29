ROLE_WEIGHT = {"CEO": 100, "Director": 60, "Manager": 30, "Employee": 10, "Admin": 10}

# phrase -> urgency points; the sum is capped at 10
URGENCY_KEYWORDS = {
    "urgent": 4,
    "outage": 4,
    "down": 3,
    "not working": 3,
    "cannot": 2,
}


def keyword_urgency(text: str) -> int:
    t = text.lower()
    return min(10, sum(pts for kw, pts in URGENCY_KEYWORDS.items() if kw in t))


def clamp_urgency(value) -> int:
    try:
        return max(0, min(10, int(value)))
    except (TypeError, ValueError):
        return 0


def compute_priority(role: str, urgency: int) -> int:
    return ROLE_WEIGHT.get(role, 10) + clamp_urgency(urgency)
