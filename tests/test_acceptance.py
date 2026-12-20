"""Offline acceptance checks. All mutations are restricted to disposable demo databases."""

import json
import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

import demo_app
import market_data
from backend import knowledge, rag
from backend.database import initialize, make_engine
from backend.kite_stop_loss import rules, evaluate


def test_stop_loss_not_top_stocks():
    result = rag.answer("Explain stop loss")
    assert not result.metrics and "threshold" in result.answer
    assert len(rag.answer("top stocks").metrics) == 5


def test_guide_only(monkeypatch, tmp_path):
    assert knowledge.APPROVED == ("guide.json",)
    approved = knowledge.ROOT / "guide.json"
    assert not approved.is_symlink()
    assert knowledge.index() == json.loads(approved.read_text())
    (tmp_path / "guide.json").write_bytes(approved.read_bytes())
    for name in (
        "paper.pdf",
        "technical_report.md",
        "evaluation_dataset.json",
        "internal.txt",
    ):
        (tmp_path / name).write_text("restrictedcanary")
    monkeypatch.setattr(knowledge, "ROOT", tmp_path)
    knowledge.index.cache_clear()
    try:
        assert not knowledge.retrieve("restrictedcanary")
        assert knowledge.index() == json.loads(approved.read_text())
    finally:
        knowledge.index.cache_clear()


def test_cache(monkeypatch, tmp_path):
    for symbol in market_data.STOCKS:
        history = market_data.get_history(symbol)
        quote = market_data.get_stock_quote(symbol)
        assert quote["price"] == pytest.approx(history.close.iloc[-1], abs=0.005)
        assert quote["is_stale"] and quote["as_of"] == str(history.date.iloc[-1].date())
    demo_app.reference_price.cache_clear()
    demo_app.reference_price("TCS")
    demo_app.reference_price("TCS")
    assert demo_app.reference_price.cache_info().hits == 1
    monkeypatch.setattr(market_data, "DATA_DIR", tmp_path)
    with pytest.raises(FileNotFoundError):
        market_data.get_stock_quote("TCS")
    assert rag.answer("TCS price").availability == "unavailable"


def test_simulated_stop(tmp_path):
    engine = make_engine(tmp_path / "stop.sqlite3")
    initialize(engine)
    broker = demo_app.DemoBroker()
    with engine.begin() as db:
        db.execute(
            insert(rules).values(
                account=broker.account,
                live=False,
                symbol="TCS",
                product="MIS",
                side="long",
                direction="above",
                threshold=99,
                quantity=1,
                delay_seconds=5,
                stop_price=95,
                limit_price=94,
                state="armed",
            )
        )
    for t, state in [(0, "countdown"), (4, "countdown"), (5, "simulated")]:
        evaluate(engine, broker, False, clock=lambda: t)
        with engine.connect() as db:
            assert db.scalar(select(rules.c.state)) == state
            assert db.scalar(select(rules.c.broker_id)) is None
    engine.dispose()


def test_paper_and_chat(tmp_path):
    engine = make_engine(tmp_path / "paper.sqlite3")
    app = demo_app.main.create_app(engine, demo=True)
    with TestClient(app) as client:
        chat = "/api/assistant/chat"
        trades = "/api/portfolio/trades"

        def ask(q):
            return client.post(chat, json={"question": q}).raise_for_status().json()

        def signup():
            client.cookies.clear()
            pw = secrets.token_urlsafe()
            client.post(
                "/signup",
                data=dict(email=f"{uuid4().hex}@example.org", password=pw, confirm=pw),
            )
            assert client.get("/api/portfolio").json() == []

        assert client.get("/api/assistant/status").status_code == 401
        signup()
        assert client.post("/api/watchlist", json={"symbol": "TCS"}).status_code == 201
        assert (
            client.post(
                "/api/portfolio", json=dict(symbol="TCS", quantity=1, average_cost=80)
            ).status_code
            == 201
        )
        buy = dict(symbol="TCS", quantity=2, side="buy", request_id=str(uuid4()))
        assert client.post(trades, json=buy).status_code == 201
        assert client.post(trades, json=buy).status_code == 201
        assert len(client.get(trades).json()) == 1
        assert ask("my portfolio")["metrics"]["unrealized_INR"] == 20
        sale = dict(symbol="TCS", quantity=1, side="sell", request_id=str(uuid4()))
        assert client.post(trades, json=sale).json()["realized_pl"] == 20
        assert (
            client.post(
                trades, json=dict(sale, quantity=3, request_id=str(uuid4()))
            ).status_code
            == 409
        )
        assert (
            client.post(
                "/api/alerts", json=dict(symbol="TCS", threshold=10, direction="below")
            ).status_code
            == 201
        )

        def snapshot():
            return [
                client.get(p).json()
                for p in (trades, "/api/portfolio", "/api/watchlist", "/api/alerts")
            ]

        before = snapshot()
        for q in (
            "buy TCS",
            "sell TCS",
            "cancel my alerts",
            "place order",
            "delete my portfolio",
        ):
            assert ask(q)["availability"] == "unavailable"
        assert snapshot() == before
        report = ask("my portfolio")
        assert (
            report["metrics"]["value_INR"] == 200
            and report["metrics"]["realized_INR"] == 20
        )
        assert report["mode"] == "retrieval-only" and report["sources"]
        assert ask("my alerts")["metrics"]["price"][0]["threshold"] == 10
        assert (
            client.get("/api/stocks/TCS/model").json()["forecast"]
            == ask("TCS prediction")["metrics"]["TCS"]["next_session"]
        )
        signup()
        assert ask("my portfolio")["metrics"]["value_INR"] == 0
        assert not ask("my alerts")["metrics"]["price"]
        assert not client.get(trades).json() and not client.get("/api/watchlist").json()
    engine.dispose()
