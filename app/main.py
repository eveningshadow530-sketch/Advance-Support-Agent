import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Load .env from the project root before anything reads LLM_* (real env vars win).
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)

from . import db, grouping, llm, seed  # noqa: E402
from .llm import DEPARTMENTS  # noqa: E402
from .priority import ROLE_WEIGHT, compute_priority, rules_role_tier, with_affected_bonus  # noqa: E402
from .routing import DEFAULT_TIPS, analyze_complaint  # noqa: E402

STATUSES = ["open", "in_progress", "resolved"]
STATIC = Path(__file__).parent / "static"


def refresh_priority(conn, inc_id: int) -> None:
    """Incident priority = best (role + urgency) of its complaints + affected-people bonus."""
    base, affected = conn.execute(
        "SELECT MAX(priority), COUNT(DISTINCT user_id) FROM complaints WHERE incident_id=?", (inc_id,)
    ).fetchone()
    conn.execute("UPDATE incidents SET priority=? WHERE id=?",
                 (with_affected_bonus(base or 0, affected or 1), inc_id))


def guest_user(conn, name: str, tier: str) -> int:
    """Reuse the guest row with this name and tier, or create it."""
    row = conn.execute("SELECT id FROM users WHERE is_guest=1 AND name=? AND role=?", (name, tier)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO users (name, role, department, is_guest) VALUES (?,?,?,1)",
                        (name, tier, "General")).lastrowid


def submit_complaint(conn, user_id: Optional[int], text: str, guest: Optional[dict] = None) -> dict:
    """Triage (one LLM call, keyword fallback), group and store one complaint.
    `guest` = {"name", "role"} instead of user_id: the tier is judged by the AI or by rules."""
    user = None
    if guest is None:
        user = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if user is None:
            raise ValueError("unknown user")
    start = time.monotonic()
    deadline = start + llm.BUDGET_SECS
    ai = analyze_complaint(text, deadline, user["role"] if user else "", guest["role"] if guest else None)
    role_tier = role_source = None
    if guest is not None:
        if ai["classified_by"] == "llm" and ai.get("role_tier"):
            role_tier, role_source = ai["role_tier"], "ai"
        else:
            role_tier, role_source = rules_role_tier(guest["role"]), "rules"
        user_id = guest_user(conn, guest["name"] or "Guest", role_tier)
        role = role_tier
    else:
        role = user["role"]
    dept, urgency = ai["department"], ai["urgency"]
    priority = compute_priority(role, urgency)
    inc_id = grouping.find_incident(conn, dept, text,
                                    deadline=deadline if ai["classified_by"] == "llm" else None)
    triage_ms = max(1, int((time.monotonic() - start) * 1000))
    now = db.now_iso()
    merged = inc_id is not None
    if not merged:
        cur = conn.execute(
            "INSERT INTO incidents (title, department, status, priority, created_at, summary, "
            "suggested_fix) VALUES (?,?,?,?,?,?,?)",
            (text.strip()[:80], dept, "open", priority, now, ai["summary"], ai["suggested_fix"]),
        )
        inc_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO complaints (user_id, incident_id, text, department, classified_by, "
        "urgency, priority, created_at, summary, suggested_fix, triage_ms, priority_reason) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (user_id, inc_id, text, dept, ai["classified_by"], urgency, priority, now,
         ai["summary"], ai["suggested_fix"], triage_ms, ai["priority_reason"]),
    )
    refresh_priority(conn, inc_id)
    conn.commit()
    incident = get_incident(conn, inc_id)
    return {
        "complaint": dict(conn.execute("SELECT * FROM complaints WHERE id=?", (cur.lastrowid,)).fetchone()),
        "incident": incident,
        "merged": merged,
        "role_tier": role_tier or role,
        "role_source": role_source,
        **queue_info(conn, incident),
    }


def queue_info(conn, incident: dict) -> dict:
    """Queue position among non-resolved incidents, and how the incident's priority adds up."""
    open_count = conn.execute("SELECT COUNT(*) FROM incidents WHERE status!='resolved'").fetchone()[0]
    ahead = conn.execute(
        "SELECT COUNT(*) FROM incidents WHERE status!='resolved' AND (priority>? OR (priority=? AND id<?))",
        (incident["priority"], incident["priority"], incident["id"])).fetchone()[0]
    best = conn.execute(
        "SELECT c.urgency, c.priority, c.priority_reason, u.role FROM complaints c JOIN users u ON u.id=c.user_id "
        "WHERE c.incident_id=? ORDER BY c.priority DESC, c.id LIMIT 1", (incident["id"],)).fetchone()
    return {
        "queue_position": ahead + 1,
        "open_count": open_count,
        "priority_reason": best["priority_reason"],
        "priority_breakdown": {
            "role": best["role"],
            "role_weight": ROLE_WEIGHT.get(best["role"], 10),
            "urgency": best["urgency"],
            "affected_bonus": incident["priority"] - best["priority"],
        },
    }


def get_incident(conn, inc_id: int, with_complaints: bool = False) -> Optional[dict]:
    row = conn.execute(
        "SELECT i.*, (SELECT COUNT(DISTINCT user_id) FROM complaints WHERE incident_id=i.id) "
        "AS affected_count, "
        "(SELECT COUNT(*) FROM complaints WHERE incident_id=i.id) AS complaint_count, "
        "(SELECT classified_by FROM complaints WHERE incident_id=i.id ORDER BY id LIMIT 1) "
        "AS classified_by, "
        "(SELECT priority_reason FROM complaints WHERE incident_id=i.id ORDER BY priority DESC, id LIMIT 1) "
        "AS priority_reason FROM incidents i WHERE i.id=?",
        (inc_id,),
    ).fetchone()
    if row is None:
        return None
    inc = dict(row)
    if with_complaints:
        inc["complaints"] = [
            dict(r)
            for r in conn.execute(
                "SELECT c.*, u.name AS user_name, u.role AS user_role, u.is_guest AS user_is_guest FROM complaints c "
                "JOIN users u ON u.id=c.user_id WHERE c.incident_id=? ORDER BY c.id",
                (inc_id,),
            )
        ]
    return inc


def reset_demo(conn) -> None:
    conn.executescript("DELETE FROM complaints; DELETE FROM incidents; DELETE FROM users;"
                       "DELETE FROM sqlite_sequence;")
    seed.seed_users(conn)
    seed.seed_demo_complaints(conn, submit_complaint)


def compute_stats(conn) -> dict:
    complaints = conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0]
    incidents = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    open_inc = conn.execute("SELECT COUNT(*) FROM incidents WHERE status!='resolved'").fetchone()[0]
    reassigned = conn.execute("SELECT COUNT(*) FROM incidents WHERE reassigned=1").fetchone()[0]
    avg = conn.execute("SELECT AVG(triage_ms) FROM complaints WHERE triage_ms>0").fetchone()[0]
    by_dept = {d: 0 for d in DEPARTMENTS}
    for r in conn.execute("SELECT department, COUNT(*) n FROM incidents WHERE status!='resolved' "
                          "GROUP BY department"):
        by_dept[r["department"]] = r["n"]
    saved = max(complaints - incidents, 0)
    return {
        "open_incidents": open_inc,
        "total_incidents": incidents,
        "total_complaints": complaints,
        "duplicates_merged": saved,
        "tickets_saved": saved,
        "avg_triage_ms": round(avg) if avg else 0,
        "auto_routed_pct": round(100 * (incidents - reassigned) / incidents) if incidents else 100,
        "incidents_by_department": by_dept,
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = db.get_conn()
    try:
        db.init_db(conn)
        seed.seed_if_empty(conn, submit_complaint)
    finally:
        conn.close()
    yield


app = FastAPI(title="Advance Support Agent", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def require_admin(x_role: Optional[str]):
    if x_role != "Admin":
        raise HTTPException(403, "Admin role required (X-Role: Admin)")


class ComplaintIn(BaseModel):
    user_id: Optional[int] = None
    guest_name: Optional[str] = None
    guest_role: Optional[str] = None
    text: str


class IncidentPatch(BaseModel):
    status: Optional[str] = None
    department: Optional[str] = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/ai/status")
def ai_status():
    return llm.status()


@app.get("/api/stats")
def stats():
    conn = db.get_conn()
    try:
        return compute_stats(conn)
    finally:
        conn.close()


@app.get("/api/users")
def list_users():
    conn = db.get_conn()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM users WHERE is_guest=0 ORDER BY id")]
    finally:
        conn.close()


@app.get("/api/users/{user_id}/complaints")
def user_complaints(user_id: int):
    conn = db.get_conn()
    try:
        rows = conn.execute(
            "SELECT c.id, c.text, c.summary, c.department, c.urgency, c.created_at, c.incident_id, "
            "i.status AS incident_status, i.title AS incident_title, "
            "(SELECT COUNT(DISTINCT user_id) FROM complaints WHERE incident_id=c.incident_id) "
            "AS affected_count FROM complaints c JOIN incidents i ON i.id=c.incident_id "
            "WHERE c.user_id=? ORDER BY c.id DESC", (user_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.get("/api/complaints")
def complaints_by_ids(ids: str = ""):
    try:
        id_list = [int(x) for x in ids.split(",") if x.strip()][:50]
    except ValueError:
        raise HTTPException(422, "ids must be comma-separated integers")
    if not id_list:
        return []
    conn = db.get_conn()
    try:
        rows = conn.execute(
            "SELECT c.id, c.text, c.summary, c.department, c.urgency, c.created_at, c.incident_id, "
            "i.status AS incident_status, i.title AS incident_title, "
            "(SELECT COUNT(DISTINCT user_id) FROM complaints WHERE incident_id=c.incident_id) "
            "AS affected_count FROM complaints c JOIN incidents i ON i.id=c.incident_id "
            f"WHERE c.id IN ({','.join('?' * len(id_list))}) ORDER BY c.id DESC", id_list).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/complaints")
def post_complaint(body: ComplaintIn):
    if not body.text.strip():
        raise HTTPException(422, "text must not be empty")
    conn = db.get_conn()
    try:
        if body.user_id is None:
            guest = {"name": (body.guest_name or "").strip()[:60], "role": (body.guest_role or "").strip()[:80]}
            return submit_complaint(conn, None, body.text, guest)
        return submit_complaint(conn, body.user_id, body.text)
    except ValueError:
        raise HTTPException(404, "user not found")
    finally:
        conn.close()


@app.get("/api/incidents")
def list_incidents(department: Optional[str] = None, status: Optional[str] = None):
    conn = db.get_conn()
    try:
        sql, args = "SELECT id FROM incidents WHERE 1=1", []
        if department:
            sql += " AND department=?"
            args.append(department)
        if status:
            sql += " AND status=?"
            args.append(status)
        sql += " ORDER BY priority DESC, id"
        return [get_incident(conn, r["id"]) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


@app.get("/api/incidents/{inc_id}")
def read_incident(inc_id: int):
    conn = db.get_conn()
    try:
        inc = get_incident(conn, inc_id, with_complaints=True)
    finally:
        conn.close()
    if inc is None:
        raise HTTPException(404, "incident not found")
    return inc


@app.patch("/api/incidents/{inc_id}")
def patch_incident(inc_id: int, body: IncidentPatch, x_role: Optional[str] = Header(None)):
    require_admin(x_role)
    if body.status is not None and body.status not in STATUSES:
        raise HTTPException(422, f"status must be one of {STATUSES}")
    if body.department is not None and body.department not in DEPARTMENTS:
        raise HTTPException(422, f"department must be one of {DEPARTMENTS}")
    conn = db.get_conn()
    try:
        current = get_incident(conn, inc_id)
        if current is None:
            raise HTTPException(404, "incident not found")
        if body.status is not None:
            conn.execute("UPDATE incidents SET status=? WHERE id=?", (body.status, inc_id))
        if body.department is not None and body.department != current["department"]:
            conn.execute("UPDATE incidents SET department=?, reassigned=1 WHERE id=?",
                         (body.department, inc_id))
        conn.commit()
        return get_incident(conn, inc_id, with_complaints=True)
    finally:
        conn.close()


@app.post("/api/incidents/{inc_id}/draft-reply")
def draft_reply(inc_id: int):
    conn = db.get_conn()
    try:
        inc = get_incident(conn, inc_id, with_complaints=True)
    finally:
        conn.close()
    if inc is None:
        raise HTTPException(404, "incident not found")
    text = llm.draft_reply(inc, inc["complaints"])
    if text:
        return {"reply": text, "generated_by": "llm"}
    names = []
    for c in inc["complaints"]:
        if c["user_name"] not in names:
            names.append(c["user_name"])
    greet = ", ".join(names[:5]) + (" and others" if len(names) > 5 else "")
    tip = inc.get("suggested_fix") or DEFAULT_TIPS.get(inc["department"], "")
    state = {"open": "We have received your report and the team is looking into it.",
             "in_progress": "The team is actively working on it.",
             "resolved": "The issue has been resolved. Please tell us if it comes back."}[inc["status"]]
    reply = (f"Hi {greet},\n\nThanks for reporting: \"{inc['summary'] or inc['title']}\". {state} "
             f"In the meantime you could try this: {tip}\n\nWe will update you as soon as we know more.\n"
             f"- {inc['department']} team")
    return {"reply": reply, "generated_by": "template"}


@app.post("/api/demo/reset")
def demo_reset(x_role: Optional[str] = Header(None)):
    require_admin(x_role)
    conn = db.get_conn()
    try:
        reset_demo(conn)
    finally:
        conn.close()
    return {"status": "reset"}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/admin")
def admin_page():
    return FileResponse(STATIC / "admin.html")
