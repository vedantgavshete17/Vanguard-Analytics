import re
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from backend import login, owner_credentials
from backend.database import make_engine
from backend.main import create_app


def test_owner_email_and_authenticator(tmp_path, monkeypatch):
    monkeypatch.setenv("VANGUARD_LOGIN_USERNAME", "owner")
    monkeypatch.setenv("VANGUARD_LOGIN_PASSWORD", "setup-password")
    step = [1_000_000]
    monkeypatch.setattr(owner_credentials, "time", SimpleNamespace(time=lambda: step[0] * 30))
    engine = make_engine(tmp_path / "owner.sqlite3")
    setup_login = {"username": "owner", "password": "setup-password"}
    email_login = {"username": "owner@example.net", "password": "a-new-strong-password"}
    with TestClient(create_app(engine), follow_redirects=False) as client:
        assert client.get("/account/sign-in").headers["location"] == "/login"
        assert client.post("/login", data=setup_login).headers["location"] == "/"
        account = "/account/sign-in"
        result = client.post(account, data={
            "action": "save", "current_password": "setup-password",
            "email": email_login["username"], "password": email_login["password"], "confirm": email_login["password"],
        })
        assert result.headers["location"].endswith("status=saved")
        assert email_login["password"] not in owner_credentials.owner(engine)["password_hash"]
        result = client.post(account, data={"action": "start", "current_password": email_login["password"]})
        assert result.headers["location"] == account
        key = re.search(r"<code>([A-Z2-7]+)</code>", client.get(account).text)[1]
        result = client.post(account, data={
            "action": "enable", "current_password": email_login["password"],
            "code": owner_credentials.totp_code(key, step[0]),
        })
        assert result.headers["location"].endswith("status=enabled")
        client.post("/logout")
        assert client.post("/login", data=setup_login).headers["location"].endswith("status=invalid")
        assert client.post("/login", data=email_login).headers["location"] == "/login/mfa"
        assert client.get("/api/health").status_code == 401
        assert client.post("/login/mfa", data={"code": owner_credentials.totp_code(key, step[0])}).headers[
            "location"
        ].endswith("status=code")
        step[0] += 1
        assert client.post("/login/mfa", data={"code": owner_credentials.totp_code(key, step[0])}).headers[
            "location"
        ] == "/"
        assert client.get("/api/health").status_code == 200
    engine.dispose()


def test_google_owner_sign_in(tmp_path, monkeypatch):
    monkeypatch.setenv("VANGUARD_GOOGLE_CLIENT_ID", "mock-client")
    monkeypatch.setenv("VANGUARD_GOOGLE_CLIENT_SECRET", "mock-secret")
    monkeypatch.setenv("VANGUARD_GOOGLE_EMAIL", "owner@gmail.com")
    monkeypatch.setenv("VANGUARD_GOOGLE_REDIRECT_URI", "http://testserver/login/google/callback")
    engine = make_engine(tmp_path / "google.sqlite3")
    with TestClient(create_app(engine), follow_redirects=False) as client:
        assert "Continue with Google" in client.get("/login").text
        location = client.get("/login/google").headers["location"]
        query = parse_qs(urlsplit(location).query)
        assert query["code_challenge_method"] == ["S256"]
        assert client.get("/login/google/callback", params={"code": "fake", "state": "wrong"}).headers[
            "location"
        ].endswith("status=google")
        state = parse_qs(urlsplit(client.get("/login/google").headers["location"]).query)["state"][0]
        reply = AsyncMock()
        reply.__aenter__.return_value = reply
        reply.post.return_value = SimpleNamespace(raise_for_status=lambda: None,
                                                  json=lambda: {"access_token": "mock-token"})
        reply.get.return_value = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "sub": "stable-google-id", "email": "owner@gmail.com", "email_verified": True,
        })
        monkeypatch.setattr(login.httpx, "AsyncClient", lambda **_kwargs: reply)
        result = client.get("/login/google/callback", params={"code": "mock-code", "state": state})
        assert result.headers["location"] == "/"
        assert reply.post.call_args.kwargs["data"]["code_verifier"]
        assert owner_credentials.owner(engine)["google_subject"] == "stable-google-id"
        assert client.get("/api/health").status_code == 200
    engine.dispose()


def test_signup_keeps_member_workspaces_and_owner_broker_separate(tmp_path, monkeypatch):
    from uuid import uuid4

    monkeypatch.setenv("VANGUARD_LOGIN_USERNAME", "private-owner")
    monkeypatch.setenv("VANGUARD_LOGIN_PASSWORD", "private-owner-password")
    engine = make_engine(tmp_path / "members.sqlite3")
    password = "a-unique-member-password"
    with TestClient(create_app(engine), follow_redirects=False) as client:
        assert client.get("/signup").status_code == 200
        assert client.get("/api/portfolio").status_code == 401

        def register(email):
            return client.post("/signup", data={
                "email": email, "password": password, "confirm": password,
            })

        assert register("alice@example.net").headers["location"] == "/"
        assert client.get("/api/kite/stop-loss", headers={"Authorization": "Bearer owner-token"}).status_code == 403
        assert client.post("/api/watchlist", json={"symbol": "TCS"}).status_code == 201
        assert client.post("/api/portfolio/trades", json={
            "symbol": "TCS", "side": "buy", "quantity": 3, "request_id": str(uuid4()),
        }).status_code == 201
        alert = client.post("/api/alerts", json={"symbol": "TCS", "direction": "above", "threshold": 1}).json()
        assert client.post("/api/alerts/evaluate").json()["events"]
        alice_html = client.get("/").text
        client.post("/logout")

        assert "already in use" in register(" ALICE@example.net ").text
        assert register("bob@example.net").headers["location"] == "/"
        assert client.get("/api/watchlist").json() == []
        assert client.get("/api/portfolio").json() == []
        assert client.get("/api/portfolio/trades").json() == []
        assert client.get("/api/alerts").json() == {"alerts": [], "events": []}
        assert client.delete(f"/api/alerts/{alert['id']}").status_code == 404
        assert client.get("/api/reports").json()["position_count"] == 0
        assert alice_html != client.get("/").text
        client.post("/logout")

        assert client.post("/login", data={"username": "private-owner",
                                         "password": "private-owner-password"}).headers["location"] == "/"
        assert client.get("/api/portfolio").json() == []
        client.post("/logout")

    with TestClient(create_app(engine), follow_redirects=False) as restarted:
        assert restarted.post("/login", data={"username": "alice@example.net", "password": password}).headers[
            "location"
        ] == "/"
        assert restarted.get("/api/portfolio").json()[0]["quantity"] == 3
        assert restarted.get("/api/watchlist").json() == [{"symbol": "TCS"}]
        assert len(restarted.get("/api/alerts").json()["events"]) == 1
    engine.dispose()


def test_briefing_only_on_first_dashboard_after_sign_in(tmp_path, monkeypatch):
    monkeypatch.setenv("VANGUARD_LOGIN_USERNAME", "asha.patel")
    monkeypatch.setenv("VANGUARD_LOGIN_PASSWORD", "setup-password")
    engine = make_engine(tmp_path / "briefing.sqlite3")
    with TestClient(create_app(engine), follow_redirects=False) as client:
        for _ in range(2):
            result = client.post("/login", data={"username": "asha.patel", "password": "setup-password"})
            assert result.status_code == 303
            assert client.get("/api/health").status_code == 200
            first = client.get("/").text
            assert 'data-briefing="yes"' in first
            assert 'data-first-name="Asha"' in first
            assert 'data-briefing="no"' in client.get("/").text
            client.post("/logout")
    engine.dispose()
