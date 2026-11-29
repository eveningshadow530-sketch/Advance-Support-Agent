import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import db, grouping, seed  # noqa: E402
from app.main import submit_complaint  # noqa: E402
from app.priority import compute_priority  # noqa: E402
from app.routing import classify_complaint  # noqa: E402


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    c = db.get_conn()
    db.init_db(c)
    seed.seed_users(c)
    yield c
    c.close()


def uid(conn, name):
    return conn.execute("SELECT id FROM users WHERE name=?", (name,)).fetchone()["id"]


def test_ceo_outranks_director_even_at_max_urgency():
    assert compute_priority("CEO", 0) > compute_priority("Director", 10)


def test_fallback_routes_internet_to_it():
    dept, _, by = classify_complaint("The internet is down on my floor")
    assert dept == "IT/Network"
    assert by == "fallback"


def test_three_similar_internet_complaints_group(conn):
    last = None
    for name in ["Tom Becker", "Aisha Khan", "Luis Moreno"]:
        last = submit_complaint(conn, uid(conn, name), "Internet is down in the office")
    assert conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 1
    assert last["incident"]["affected_count"] == 3


def test_resolved_incident_not_reused(conn):
    first = submit_complaint(conn, uid(conn, "Tom Becker"), "Internet is down")
    conn.execute("UPDATE incidents SET status='resolved' WHERE id=?", (first["incident"]["id"],))
    conn.commit()
    second = submit_complaint(conn, uid(conn, "Aisha Khan"), "Internet is down")
    assert second["incident"]["id"] != first["incident"]["id"]


def test_old_incident_not_reused(conn):
    first = submit_complaint(conn, uid(conn, "Tom Becker"), "Internet is down")
    future = datetime.now(timezone.utc) + timedelta(hours=25)
    assert grouping.find_incident(conn, "IT/Network", "Internet is down", now=future) is None
    assert grouping.find_incident(conn, "IT/Network", "Internet is down") == first["incident"]["id"]
