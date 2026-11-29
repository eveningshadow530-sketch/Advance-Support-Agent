USERS = [
    ("Sarah Chen", "CEO", "Admin"),
    ("David Okafor", "Director", "Finance"),
    ("Priya Nair", "Manager", "HR"),
    ("Tom Becker", "Employee", "Finance"),
    ("Aisha Khan", "Employee", "Facilities"),
    ("Luis Moreno", "Employee", "HR"),
    ("Mei Lin", "Employee", "Finance"),
    ("Ahmed Raza", "Admin", "IT/Network"),
]

# (user name, text)
DEMO_COMPLAINTS = [
    ("Sarah Chen", "The AC in the boardroom is not working and the board meets in an hour"),
    ("Tom Becker", "The internet is down on the 3rd floor"),
    ("Aisha Khan", "Internet down again, cannot load any pages"),
    ("Luis Moreno", "No internet connection at my desk, internet is down"),
    ("Mei Lin", "Our internet is not working since morning"),
    ("Priya Nair", "I need to apply for annual leave next month, how does the leave policy work?"),
]


def seed_users(conn) -> None:
    conn.executemany("INSERT INTO users (name, role, department) VALUES (?,?,?)", USERS)
    conn.commit()


def seed_demo_complaints(conn, submit) -> None:
    """`submit(conn, user_id, text)` is injected to avoid a circular import."""
    ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM users")}
    for name, text in DEMO_COMPLAINTS:
        submit(conn, ids[name], text)


def seed_if_empty(conn, submit) -> None:
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        seed_users(conn)
        seed_demo_complaints(conn, submit)
