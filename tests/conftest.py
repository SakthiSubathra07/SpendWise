import os
import tempfile
import uuid

import pytest

BOOTSTRAP_DB = os.path.join(tempfile.gettempdir(), f"spendwise-test-{uuid.uuid4().hex}.db")
os.environ["SPENDWISE_DB"] = BOOTSTRAP_DB
os.environ.pop("DATABASE_URL", None)

import app as spendwise


@pytest.fixture
def application(tmp_path, monkeypatch):
    monkeypatch.setattr(spendwise, "DB_PATH", str(tmp_path / "spendwise-test.db"))
    spendwise.app.config.update(TESTING=True)
    spendwise.init_db()
    yield spendwise.app


@pytest.fixture
def client(application):
    return application.test_client()


def register_user(client, email="student@example.test", password="StrongPass123", allowance="5000", allowance_day="1"):
    response = client.get("/register")
    token = response.data.decode().split('name="csrf" value="', 1)[1].split('"', 1)[0]
    return client.post("/register", data={
        "csrf": token,
        "name": "Test Student",
        "email": email,
        "password": password,
        "allowance": allowance,
        "allowance_day": allowance_day,
        "living": "hostel",
        "year": "1st year",
    })


def csrf_headers(client):
    response = client.get("/")
    token = response.data.decode().split('<meta name="csrf-token" content="', 1)[1].split('"', 1)[0]
    return {"X-CSRF-Token": token}


@pytest.fixture
def register():
    return register_user


@pytest.fixture
def api_headers():
    return csrf_headers


def pytest_sessionfinish(session, exitstatus):
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            os.remove(BOOTSTRAP_DB + suffix)
        except FileNotFoundError:
            pass
