from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import db, grouping, seed
from .llm import DEPARTMENTS
from .priority import compute_priority
from .routing import classify_complaint

STATUSES = ["open", "in_progress", "resolved"]
STATIC = Path(__file__).parent / "static"


def submit_complaint(conn, user_id: int, text: str) -> dict:
    """Classify, prioritize, group and store one complaint. Returns {complaint, incident}."""
    user = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if user is None:
        raise ValueError("unknown user")
    dept, urgency, by = classify_complaint(text)
    priority = compute_priority(user["role"], urgency)
    now = db.now_iso()

    inc_id = grouping.find_incident(conn, dept, text)
    if inc_id is None:
        cur = conn.execute(
            "INSERT INTO incidents (title, department, status, priority, created_at) "
            "VALUES (?,?,?,?,?)",
            (text.strip()[:80], dept, "open", priority, now),
        )
        inc_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO complaints (user_id, incident_id, text, department, classified_by, "
        "urgency, priority, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (user_id, inc_id, text, dept, by, urgency, priority, now),
    )
    conn.execute(
        "UPDATE incidents SET priority=(SELECT MAX(priority) FROM complaints WHERE incident_id=?) "
        "WHERE id=?",
        (inc_id, inc_id),
    )
    conn.commit()
    return {
        "complaint": dict(conn.execute("SELECT * FROM complaints WHERE id=?", (cur.lastrowid,)).fetchone()),
        "incident": get_incident(conn, inc_id),
    }


def get_incident(conn, inc_id: int, with_complaints: bool = False) -> Optional[dict]:
    row = conn.execute(
        "SELECT i.*, (SELECT COUNT(DISTINCT user_id) FROM complaints WHERE incident_id=i.id) "
        "AS affected_count, "
        "(SELECT classified_by FROM complaints WHERE incident_id=i.id ORDER BY id LIMIT 1) "
        "AS classified_by FROM incidents i WHERE i.id=?",
        (inc_id,),
    ).fetchone()
    if row is None:
        return None
    inc = dict(row)
    if with_complaints:
        inc["complaints"] = [
            dict(r)
            for r in conn.execute(
                "SELECT c.*, u.name AS user_name, u.role AS user_role FROM complaints c "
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


def require_admin(x_role: Optional[str]):
    if x_role != "Admin":
        raise HTTPException(403, "Admin role required (X-Role: Admin)")


class ComplaintIn(BaseModel):
    user_id: int
    text: str


class IncidentPatch(BaseModel):
    status: Optional[str] = None
    department: Optional[str] = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/users")
def list_users():
    conn = db.get_conn()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM users ORDER BY id")]
    finally:
        conn.close()


@app.post("/api/complaints")
def post_complaint(body: ComplaintIn):
    if not body.text.strip():
        raise HTTPException(422, "text must not be empty")
    conn = db.get_conn()
    try:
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
        if get_incident(conn, inc_id) is None:
            raise HTTPException(404, "incident not found")
        if body.status is not None:
            conn.execute("UPDATE incidents SET status=? WHERE id=?", (body.status, inc_id))
        if body.department is not None:
            conn.execute("UPDATE incidents SET department=? WHERE id=?", (body.department, inc_id))
        conn.commit()
        return get_incident(conn, inc_id, with_complaints=True)
    finally:
        conn.close()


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
