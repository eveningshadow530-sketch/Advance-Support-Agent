import re

ROLE_WEIGHT = {"CEO": 100, "Director": 60, "Manager": 30, "Employee": 10, "Admin": 10}

URGENCY_BASE = 3
URGENCY_STEP = 2  # per keyword, total capped at 10
URGENCY_KEYWORDS = ["down", "not working", "outage", "cannot", "can't", "urgent", "asap", "client",
                    "customer", "board", "meeting", "deadline", "everyone", "all", "whole team",
                    "safety", "fire", "leak", "smoke", "security", "breach"]
LOW_IMPACT = ["request", "update", "new", "would like"]  # lower urgency by 1 in total
AFFECTED_STEP = 4      # points per extra affected person
AFFECTED_MAX_EXTRA = 5  # extra people that count
NON_CEO_CAP = 99


def _has(t: str, kw: str, stem: bool = False) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(kw) + (r"[a-z]*" if stem else r"(?![a-z0-9])"), t) is not None


def keyword_analysis(text: str):
    """Rules fallback: (urgency 1-10, priority_reason)."""
    t = text.lower().replace("\u2019", "'")
    hits = [kw for kw in URGENCY_KEYWORDS if _has(t, kw)]
    urgency = min(10, URGENCY_BASE + URGENCY_STEP * len(hits))
    low = [kw for kw in LOW_IMPACT if _has(t, kw, stem=True)]
    if low:
        urgency = max(1, urgency - 1)
    if hits:
        reason = "Rules: keywords " + ", ".join(f"'{k}'" for k in hits) + " raised urgency"
    else:
        reason = "Rules: no urgency keywords, base urgency"
    if low:
        reason += "; low-impact wording lowered it"
    return urgency, reason


ROLE_TIERS = ["CEO", "Director", "Manager", "Employee"]
_TIER_WORDS = [("CEO", ["ceo", "chief executive", "founder"]),
               ("Director", ["director", "head", "vp", "chief"]),
               ("Manager", ["manager", "lead", "supervisor"])]


def rules_role_tier(guest_role: str) -> str:
    """Rules fallback: map a free-text role/title to a hierarchy tier (default Employee)."""
    t = (guest_role or "").lower()
    for tier, words in _TIER_WORDS:
        if any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", t) for w in words):
            return tier
    return "Employee"


def keyword_urgency(text: str) -> int:
    return keyword_analysis(text)[0]


def clamp_urgency(value) -> int:
    try:
        return max(0, min(10, int(value)))
    except (TypeError, ValueError):
        return 0


def with_affected_bonus(base: int, affected_count: int) -> int:
    """base = role weight + urgency. Adds the affected-people bonus; only a CEO-level base may pass 99."""
    bonus = min(max(affected_count, 1) - 1, AFFECTED_MAX_EXTRA) * AFFECTED_STEP
    total = base + bonus
    return total if base >= ROLE_WEIGHT["CEO"] else min(total, NON_CEO_CAP)


def compute_priority(role: str, urgency: int, affected_count: int = 1) -> int:
    return with_affected_bonus(ROLE_WEIGHT.get(role, 10) + clamp_urgency(urgency), affected_count)
