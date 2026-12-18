"""Persistence and revocation across independent app instances."""
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.database import make_engine, postgres_engine
from backend.main import create_app
from backend.sessions import sessions, digest


@pytest.fixture(params=["sqlite", "postgres"])
def database(request, tmp_path):
    if request.param == "sqlite":
        return lambda: make_engine(tmp_path / "workspace.sqlite3")
    url = os.getenv("VANGUARD_TEST_POSTGRES")
    if not url:
        pytest.skip("Set VANGUARD_TEST_POSTGRES to a disposable test database")
    name = "tests_" + uuid4().hex
    return lambda: postgres_engine(url, name)


def test_session_and_workspace_survive_restart(database, monkeypatch):
    monkeypatch.setattr("backend.main.kite_settings", lambda: (None, None, False))
    email = "asha@example.org"
    password = "example-test-only"
    signup = dict(email=email, password=password, confirm=password, remember="yes")
    engine = database()
    with TestClient(create_app(engine), follow_redirects=False) as client:
        response = client.post("/signup", data=signup)
        assert response.status_code == 303
        assert "Max-Age=2592000" in response.headers["set-cookie"]
        token = client.cookies["vanguard_session"]
        with engine.connect() as conn:
            assert conn.scalar(select(sessions.c.digest)) == digest(token)
        assert 'data-briefing="yes"' in client.get("/").text
        assert client.post("/api/watchlist", json={"symbol": "TCS"}).status_code == 201
        assert client.post("/api/portfolio/trades", json={
            "symbol": "TCS", "side": "buy", "quantity": 2, "request_id": str(uuid4())
        }).status_code == 201
        assert client.post("/api/alerts", json={
            "symbol": "TCS", "direction": "above", "threshold": 1
        }).status_code == 201
        assert client.post("/api/position-alerts", json={"paper": 5, "kite": None}).status_code == 200
    engine.dispose()
    engine = database()
    with TestClient(create_app(engine), follow_redirects=False) as client:
        client.cookies.set("vanguard_session", token, domain="testserver.local")
        assert 'data-briefing="no"' in client.get("/").text
        assert client.get("/api/watchlist").json() == [{"symbol": "TCS"}]
        assert client.get("/api/portfolio").json()[0]["quantity"] == 2
        assert len(client.get("/api/portfolio/trades").json()) == 1
        assert len(client.post("/api/alerts/evaluate").json()["events"]) == 1
        assert client.get("/api/position-alerts").json()["settings"]["paper"] == 5
        assert client.post("/logout").status_code == 303
        client.cookies.set("vanguard_session", token, domain="testserver.local")
        assert client.get("/api/portfolio").status_code == 401
        assert client.post("/signup", data={**signup, "email": "bob@example.org"}).status_code == 303
        assert client.get("/api/portfolio").json() == []
        assert client.get("/api/watchlist").json() == []
        client.post("/logout")
        response = client.post("/login", data={"username": email, "password": password})
        assert "Max-Age=28800" in response.headers["set-cookie"]
        assert len(client.get("/api/portfolio").json()) == 1
        other_token = client.cookies["vanguard_session"]
        client.cookies.clear()
        client.post("/login", data={"username": email, "password": password, "remember": "yes"})
        active_token = client.cookies["vanguard_session"]
        new_password = "changed-example-password"
        saved = client.post("/account/sign-in", data={
            "action": "save", "current_password": password, "email": email,
            "password": new_password, "confirm": new_password,
        })
        assert saved.headers["location"].endswith("status=saved")
        client.cookies.set("vanguard_session", other_token, domain="testserver.local")
        assert client.get("/api/portfolio").status_code == 401
        client.cookies.set("vanguard_session", active_token, domain="testserver.local")
        assert client.get("/api/portfolio").status_code == 200
        with engine.begin() as conn:
            conn.execute(sessions.update().values(expires=0))
        assert client.get("/api/portfolio").status_code == 401
    engine.dispose()
