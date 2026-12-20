"""Isolated local demo smoke test."""

import os
import secrets
import subprocess
import sys
import time

import httpx

password = secrets.token_urlsafe(24)
with (
    subprocess.Popen(
        [sys.executable, "demo_app.py"],
        env=dict(
            PATH=os.environ["PATH"],
            PYTHON_DOTENV_DISABLED="1",
            VANGUARD_DEMO_PASSWORD=password,
        ),
        stdout=subprocess.DEVNULL,
    ) as server,
    httpx.Client(base_url="http://127.0.0.1:8010", trust_env=False) as client,
):
    try:
        for _ in range(100):
            time.sleep(0.1)
            assert server.poll() is None
            try:
                if client.get("/login").is_success:
                    break
            except httpx.ConnectError:
                continue
        assert server.poll() is None
        client.post("/login", data=dict(username="reviewer", password=password))
        for path in [
            "/",
            "/api/health",
            "/docs",
            "/openapi.json",
            "/api/stocks/TCS",
            "/api/screener",
            "/assets/app.js",
            "/api/assistant/status",
        ]:
            response = client.get(path)
            print(
                path,
                response.status_code,
                round(response.elapsed.total_seconds() * 1000, 2),
                "ms",
            )
            response.raise_for_status()
        response = client.post("/api/assistant/chat", json={"question": "TCS RSI"})
        assert response.json()["metrics"]["TCS"]["rsi"] == 44.75
        print(
            "TCS chat",
            response.status_code,
            round(response.elapsed.total_seconds() * 1000, 2),
            "ms",
        )
        if "--browser" in sys.argv:
            from browser import check

            check(password)
    finally:
        server.terminate()
