import re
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


def find_incident(conn, department: str, text: str, now: datetime | None = None):
    """Return the id of a matching open/in_progress incident, or None."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - WINDOW).isoformat()
    rows = conn.execute(
        "SELECT id, title FROM incidents WHERE department=? AND status!='resolved' "
        "AND created_at>=? ORDER BY priority DESC, id",
        (department, cutoff),
    ).fetchall()
    for inc in rows:
        candidates = [inc["title"]] + [
            r["text"]
            for r in conn.execute("SELECT text FROM complaints WHERE incident_id=?", (inc["id"],))
        ]
        if any(similar(text, c) for c in candidates):
            return inc["id"]
    return None
