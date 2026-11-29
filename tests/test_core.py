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


def test_affected_bonus_ranks_outage_higher_and_caps_non_ceo():
    assert compute_priority('Employee', 4, 4) == compute_priority('Employee', 4) + 12
    assert compute_priority('Employee', 4, 50) == compute_priority('Employee', 4) + 20  # bonus maxes at 5 extra
    assert compute_priority('Director', 10, 6) == 90
    assert compute_priority('Director', 10, 6) <= 99
    assert compute_priority('CEO', 0) > compute_priority('Director', 10, 99)


def test_incident_priority_grows_with_affected_and_fallback_fields(conn):
    first = submit_complaint(conn, uid(conn, 'Tom Becker'), 'Internet is down')
    last = None
    for name in ['Aisha Khan', 'Luis Moreno']:
        last = submit_complaint(conn, uid(conn, name), 'Internet is down')
    assert last['incident']['priority'] == first['incident']['priority'] + 8
    assert last['merged'] and last['complaint']['summary'] and last['complaint']['suggested_fix']


def test_fallback_urgency_high_for_business_impact():
    from app.priority import keyword_analysis
    urgency, reason = keyword_analysis("internet down for everyone, client meeting")
    assert urgency >= 7
    assert "'down'" in reason and "'client'" in reason
    assert keyword_analysis("would like a new chair")[0] < 3


def test_ceo_complaint_is_queue_position_one(conn):
    submit_complaint(conn, uid(conn, "Tom Becker"), "Internet is down for everyone, client meeting")
    r = submit_complaint(conn, uid(conn, [x["name"] for x in conn.execute("SELECT name FROM users WHERE role='CEO'")][0]),
                         "Need kitchen utensils updated in upper floor")
    assert r["queue_position"] == 1
    assert r["priority_breakdown"]["role"] == "CEO" and r["priority_reason"]



def test_guest_head_of_sales_is_director_by_rules(conn):
    r = submit_complaint(conn, None, "Projector in meeting room 2 is broken", {"name": "Ali", "role": "Head of Sales"})
    assert r["role_tier"] == "Director" and r["role_source"] == "rules"
    assert r["priority_breakdown"]["role"] == "Director"
    u = conn.execute("SELECT * FROM users WHERE id=?", (r["complaint"]["user_id"],)).fetchone()
    assert u["is_guest"] == 1 and u["department"] == "General" and u["name"] == "Ali"


def test_guest_without_role_is_employee_and_reused(conn):
    a = submit_complaint(conn, None, "Internet is down", {"name": "", "role": ""})
    b = submit_complaint(conn, None, "Internet is down again", {"name": "", "role": ""})
    assert a["role_tier"] == "Employee"
    assert a["complaint"]["user_id"] == b["complaint"]["user_id"]
    assert conn.execute("SELECT name FROM users WHERE id=?", (a["complaint"]["user_id"],)).fetchone()["name"] == "Guest"


def test_guest_complaint_is_grouped_with_employee_complaint(conn):
    first = submit_complaint(conn, uid(conn, "Tom Becker"), "Internet is down in the office")
    r = submit_complaint(conn, None, "Internet is down here too", {"name": "Ali", "role": "Visitor"})
    assert r["merged"] and r["incident"]["id"] == first["incident"]["id"]
    assert r["incident"]["affected_count"] == 2


def test_rules_role_tier():
    from app.priority import rules_role_tier
    assert rules_role_tier("Chief Executive") == "CEO" and rules_role_tier("Co-Founder") == "CEO"
    assert rules_role_tier("VP Sales") == "Director" and rules_role_tier("CFO") == "Employee"
    assert rules_role_tier("Team Lead") == "Manager"
