import re
import time
from datetime import datetime, timedelta, timezone

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "to", "of", "in", "on", "at",
    "for", "and", "or", "my", "our", "it", "its", "this", "that", "i", "we", "me",
    "with", "has", "have", "had", "not", "no", "again", "please", "since", "from",
    "by", "as", "so", "can", "cannot", "very", "still", "too",
}
STRONG_KEYWORDS = {"internet", "wifi", "network", "email", "printer", "ac"}
THRESHOLD = 0.25
WINDOW = timedelta(hours=24)


def tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def similar(new_text: str, existing_text: str) -> bool:
    a, b = tokens(new_text), tokens(existing_text)
    return jaccard(a, b) >= THRESHOLD or bool(a & b & STRONG_KEYWORDS)


def _open_incidents(conn, department: str, now: datetime):
    cutoff = (now - WINDOW).isoformat()
    return conn.execute(
        "SELECT id, title FROM incidents WHERE department=? AND status!='resolved' "
        "AND created_at>=? ORDER BY priority DESC, id",
        (department, cutoff),
    ).fetchall()


def find_incident(conn, department: str, text: str, now: datetime | None = None,
                  deadline: float | None = None):
    """Return the id of a matching open/in_progress incident, or None.
    Rules first. If none match and `deadline` (time.monotonic()) is given, ask the LLM
    about at most 5 candidates inside what is left of that budget."""
    now = now or datetime.now(timezone.utc)
    rows = _open_incidents(conn, department, now)
    for inc in rows:
        candidates = [inc["title"]] + [
            r["text"]
            for r in conn.execute("SELECT text FROM complaints WHERE incident_id=?", (inc["id"],))
        ]
        if any(similar(text, c) for c in candidates):
            return inc["id"]
    if deadline is not None and rows and deadline - time.monotonic() > 1.0:
        from . import llm  # local import: grouping stays usable without network code
        return llm.same_incident(text, [dict(r) for r in rows[:5]], deadline)
    return None
