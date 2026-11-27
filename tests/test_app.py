import os
import sys
from pathlib import Path
from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash

# Ensure project root is on sys.path and required env vars exist before importing app.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-pytest")
os.environ.setdefault("EDUFLOW_ENCRYPTION_KEY", Fernet.generate_key().decode())

import db  # noqa: E402
from app import create_app  # noqa: E402
from utils import (  # noqa: E402
    calculate_grade,
    csv_cell,
    decrypt_student_password,
    encrypt_student_password,
    generate_student_password,
    prepare_results,
)


class FakeCursor:
    def __init__(self, fetchone_seq=None, fetchall_seq=None):
        self._fetchone_seq = list(fetchone_seq or [])
        self._fetchall_seq = list(fetchall_seq or [])
        self.executed = []
        self.lastrowid = 1
        self.rowcount = 1

    def execute(self, query, params=None):
        self.executed.append((query.strip(), params))

    def fetchone(self):
        if self._fetchone_seq:
            return self._fetchone_seq.pop(0)
        return None

    def fetchall(self):
        if self._fetchall_seq:
            return self._fetchall_seq.pop(0)
        return []

    def close(self):
        pass


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False
        self.rolled_back = False

    def cursor(self, dictionary=False):
        return self._cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def is_connected(self):
        return True

    def close(self):
        pass


def make_test_app(csrf_enabled=False):
    app = create_app()
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = csrf_enabled
    return app


def test_grade_and_result_helpers():
    assert calculate_grade(95) == ("O", "Pass")
    assert calculate_grade(82) == ("A+", "Pass")
    assert calculate_grade(40) == ("C", "Pass")
    assert calculate_grade(39.9) == ("F", "Fail")

    results = prepare_results([
        {"exam_name": "Midterm", "marks_obtained": 45, "max_marks": 50},
        {"exam_name": "ZeroMax", "marks_obtained": 0, "max_marks": 0},
    ])
    assert results[0]["percentage"] == 90.0
    assert results[0]["grade"] == "O"
    assert results[1]["percentage"] == 0


def test_password_encryption_and_csv_safety():
    pw = generate_student_password()
    assert len(pw) == 10
    token = encrypt_student_password(pw)
    assert decrypt_student_password(token) == pw

    assert csv_cell("=CMD()") == "'=CMD()"
    assert csv_cell("+1+1") == "'+1+1"
    assert csv_cell("Alice") == "Alice"
    assert csv_cell(None) == ""


def test_public_login_and_404():
    app = make_test_app()
    client = app.test_client()

    res = client.get("/")
    assert res.status_code == 200
    assert b"EduFlow" in res.data

    missing = client.get("/this-page-does-not-exist")
    assert missing.status_code == 404
    assert b"404" in missing.data


def test_unauthenticated_routes_redirect():
    app = make_test_app()
    client = app.test_client()

    for path in (
        "/dashboard",
        "/dashboard.html",
        "/students",
        "/courses",
        "/courses/edit/1",
        "/teachers",
        "/reports",
        "/student/profile",
        "/teacher/dashboard",
    ):
        res = client.get(path)
        assert res.status_code == 302
        assert res.headers["Location"].endswith("/")


def test_csrf_blocks_post_without_token():
    app = make_test_app(csrf_enabled=True)
    client = app.test_client()
    res = client.post("/", data={"username": "admin", "password": "secret"})
    assert res.status_code == 400


def test_role_based_access_control(monkeypatch):
    app = make_test_app()
    client = app.test_client()

    with client.session_transaction() as sess:
        sess["logged_in"] = True
        sess["role"] = "student"
        sess["student_id"] = 1

    for path in ("/dashboard", "/courses", "/teachers", "/reports"):
        res = client.get(path)
        assert res.status_code == 403
        assert b"403" in res.data

    with client.session_transaction() as sess:
        sess["logged_in"] = True
        sess["role"] = "teacher"
        sess["teacher_id"] = 2

    assert client.get("/dashboard").status_code == 403
    assert client.get("/teachers").status_code == 403

    monkeypatch.setattr(
        db,
        "get_db",
        lambda: FakeConnection(FakeCursor(fetchall_seq=[[]])),
    )
    assert client.get("/courses").status_code == 200


def test_login_success_and_invalid(monkeypatch):
    app = make_test_app()
    client = app.test_client()

    admin_user = {
        "id": 1,
        "username": "admin",
        "password_hash": generate_password_hash("StrongPass123"),
        "role": "admin",
        "student_id": None,
        "teacher_id": None,
        "is_active": 1,
    }
    monkeypatch.setattr(
        db,
        "get_db",
        lambda: FakeConnection(FakeCursor(fetchone_seq=[admin_user])),
    )
    ok = client.post("/", data={"username": "admin", "password": "StrongPass123"})
    assert ok.status_code == 302
    assert ok.headers["Location"].endswith("/dashboard")

    monkeypatch.setattr(
        db,
        "get_db",
        lambda: FakeConnection(FakeCursor(fetchone_seq=[None])),
    )
    bad = client.post("/", data={"username": "wrong", "password": "bad"})
    assert bad.status_code == 200
    assert b"Invalid username or password" in bad.data


def test_admin_dashboard_and_csv_export(monkeypatch):
    app = make_test_app()
    client = app.test_client()

    with client.session_transaction() as sess:
        sess["logged_in"] = True
        sess["role"] = "admin"

    dash_cursor = FakeCursor(
        fetchone_seq=[{"total": 10}, {"total": 4}, {"total": 20}, {"total": 15}],
        fetchall_seq=[[]],
    )
    monkeypatch.setattr(db, "get_db", lambda: FakeConnection(dash_cursor))
    dash_res = client.get("/dashboard")
    assert dash_res.status_code == 200
    assert b"10" in dash_res.data

    export_cursor = FakeCursor(
        fetchall_seq=[[
            {
                "student_id": "2026BCA001",
                "first_name": "=Formula",
                "last_name": "Student",
                "email": "s@example.com",
                "phone": "9999999999",
                "course": "BCA",
                "year": 1,
                "section": "A",
                "joining_year": 2026,
                "gender": "Other",
            }
        ]]
    )
    monkeypatch.setattr(db, "get_db", lambda: FakeConnection(export_cursor))
    csv_res = client.get("/students/export")
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.content_type
    assert b"'=Formula" in csv_res.data
