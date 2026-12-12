import json
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import backend.main as backend
import market_data
from backend.database import make_engine
from ml_engine.indicators import add_indicators
from ml_engine.prediction import evaluate_direction


@pytest.fixture(autouse=True)
def login_credentials(monkeypatch):
    monkeypatch.setenv("VANGUARD_LOGIN_USERNAME", "test-user")
    monkeypatch.setenv("VANGUARD_LOGIN_PASSWORD", "test-password")


@contextmanager
def authenticated_client(engine):
    with TestClient(backend.create_app(engine)) as client:
        result = client.post("/login", data={"username": "test-user", "password": "test-password"},
                             follow_redirects=False)
        assert result.status_code == 303
        assert result.headers["location"] == "/"
        yield client


def test_dashboard_requires_login(tmp_path):
    engine = make_engine(tmp_path / "auth.sqlite3")
    with TestClient(backend.create_app(engine)) as client:
        assert client.get("/", follow_redirects=False).headers["location"] == "/login"
        assert "Sign in" in client.get("/login").text
        assert client.get("/api/stocks").status_code == 401
        assert client.get("/openapi.json", follow_redirects=False).headers["location"] == "/login"
        rejected = client.post("/login", data={"username": "test-user", "password": "wrong"},
                               follow_redirects=False)
        assert rejected.headers["location"] == "/login?status=invalid"
        assert client.get("/api/stocks").status_code == 401
        credentials = {"username": "test-user", "password": "test-password"}
        assert client.post("/login", data=credentials, headers={"Origin": "https://other.test"}).status_code == 403
        signed_in = client.post("/login", data=credentials, follow_redirects=False)
        cookie = signed_in.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert client.get("/api/health").status_code == 200
        assert client.post("/logout", follow_redirects=False).headers["location"] == "/login"
        client.cookies.set("vanguard_session", signed_in.cookies["vanguard_session"])
        assert client.get("/api/health").status_code == 401
    engine.dispose()


@pytest.fixture
def client(tmp_path):
    engine = make_engine(tmp_path / "test.sqlite3")
    with authenticated_client(engine) as test_client:
        yield test_client
    engine.dispose()


def test_market_contract_and_dashboard(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    assert "/api/stocks/{symbol}/history" in client.get("/openapi.json").json()["paths"]
    assert client.get("/docs").status_code == 200
    assert "NSE market overview" in client.get("/").text
    assert "loadDashboard" in client.get("/assets/app.js").text
    quotes = client.get("/api/stocks").json()
    assert len(quotes) == 20
    assert all(row["price"] > 0 and row["currency"] == "INR" and row["is_stale"] for row in quotes)
    assert client.get("/api/stocks/reliance").json()["symbol"] == "RELIANCE"
    assert client.get("/api/stocks/unknown").status_code == 404
    assert client.get("/api/stocks/TCS/history?period=bad").status_code == 422
    history = client.get("/api/stocks/TCS/history?period=1mo").json()
    dates = [row["date"] for row in history["records"]]
    assert history["is_stale"] and dates == sorted(set(dates))
    assert dates[-1] == history["as_of"]
    assert all(row["symbol"] == "TCS" for row in history["records"])
    ranks = client.get("/api/screener").json()
    assert len(ranks) == 20
    assert ranks == sorted(ranks, key=lambda row: (-row["score"], row["symbol"]))
    assert all(row["score"] == sum(row["components"].values()) for row in ranks)
    json.dumps([quotes, history, ranks], allow_nan=False)


def test_invalid_rows_and_provider_failure(client, monkeypatch, tmp_path):
    history = market_data.get_history("TCS")
    invalid = history.iloc[[0]].assign(high=0)
    dirty = pd.concat([history.iloc[::-1], history.iloc[[0]], invalid])
    assert market_data.clean_history(dirty).equals(history)

    monkeypatch.setattr(market_data, "DATA_DIR", tmp_path)
    assert client.get("/api/stocks").status_code == 503
    assert client.get("/api/stocks/TCS").status_code == 503
    assert client.get("/api/stocks/TCS/history").status_code == 503
    assert client.get("/api/screener").status_code == 503
    assert client.get("/api/stocks/TCS/model").json()["status"] == "unavailable"

    ticker = Mock()
    provider_rows = history.set_index("date").rename_axis("Date").rename(columns=str.title)
    provider_rows["Adj Close"] = provider_rows["Close"]
    ticker.history.return_value = provider_rows
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=lambda _: ticker))
    assert market_data.refresh_cache(["TCS"]) == {}
    output = tmp_path / "TCS.csv"
    contents = output.read_bytes()
    assert client.get("/api/stocks/TCS").json()["source"] == "yahoo_finance_close_cache"

    ticker.history.side_effect = ConnectionError("offline")
    assert market_data.refresh_cache(["TCS"]) == {"TCS": "offline"}
    assert output.read_bytes() == contents
    assert client.get("/api/stocks/TCS").json()["is_stale"] is True


def test_indicator_fixture_and_chronological_model(client):
    closes = pd.Series(range(1, 61), dtype=float)
    fixture = pd.DataFrame({
        "date": pd.date_range("2025-01-01", periods=len(closes)),
        "open": closes, "high": closes, "low": closes, "close": closes, "volume": 100,
    })
    row = add_indicators(fixture).iloc[-1]
    assert row["sma_20"] == pytest.approx(50.5)
    assert row["sma_50"] == pytest.approx(35.5)
    assert row["rsi"] == 100
    assert row["volume_ratio"] == 1
    with pytest.raises(ValueError, match="50 trading sessions"):
        add_indicators(fixture.iloc[:49])
    assert evaluate_direction(fixture)["status"] == "unavailable"

    model = client.get("/api/stocks/TCS/model").json()
    assert model["status"] == "ok"
    assert model["train_end"] < model["test_start"] <= model["test_end"] < model["target_end"]
    assert 0 <= model["accuracy"] <= 1
    assert 0 <= model["baseline_accuracy"] <= 1
    history = client.get("/api/stocks/TCS/history?period=1mo").json()
    assert model["forecast"]["as_of"] == history["as_of"] == model["target_end"]
    assert model["forecast"]["direction"] in {"up", "flat_or_down"}
    assert model["forecast"]["train_samples"] >= model["train_samples"] + model["test_samples"]


def test_watchlist_portfolio_and_restart(tmp_path):
    database = tmp_path / "persistent.sqlite3"
    engine = make_engine(database)
    with authenticated_client(engine) as client:
        assert client.post("/api/watchlist", json={"symbol": " tcs "}).status_code == 201
        assert client.post("/api/watchlist", json={"symbol": "TCS"}).status_code == 409
        assert client.post("/api/watchlist", json={"symbol": "UNKNOWN"}).status_code == 422
        assert client.post("/api/portfolio", json={"symbol": "TCS", "quantity": 0, "average_cost": 100}).status_code == 422
        assert client.post("/api/portfolio", content='{"symbol":"TCS","quantity":1e999,"average_cost":100}',
                           headers={"Content-Type": "application/json"}).status_code == 422
        position = client.post("/api/portfolio", json={"symbol": "TCS", "quantity": 2.5, "average_cost": 100})
        assert position.status_code == 201
        position_id = position.json()["id"]
    engine.dispose()

    engine = make_engine(database)
    with authenticated_client(engine) as client:
        assert client.get("/api/watchlist").json() == [{"symbol": "TCS"}]
        row, = client.get("/api/portfolio").json()
        assert row["cost_basis"] == 250
        assert row["market_value"] == pytest.approx(row["quote"]["price"] * 2.5)
        assert row["unrealized_pl"] == pytest.approx(row["market_value"] - 250)
        assert client.get("/api/reports").json()["market_value"] == row["market_value"]
        assert client.delete(f"/api/portfolio/{position_id}").status_code == 200
        assert client.delete("/api/watchlist/TCS").status_code == 200
        assert client.get("/api/watchlist").json() == []
        assert client.get("/api/portfolio").json() == []
    engine.dispose()


def test_alert_crossings_concurrent_evaluation_and_deletion(client, monkeypatch):
    quote = {"as_of": "2025-01-01", "price": 100}
    monkeypatch.setattr(backend, "get_stock_quote", lambda _symbol: quote)
    for direction, threshold in [("above", 110), ("below", 90)]:
        response = client.post("/api/alerts", json={"symbol": "TCS", "direction": direction, "threshold": threshold})
        assert response.status_code == 201
    assert client.post("/api/alerts", json={"symbol": "TCS", "direction": "above", "threshold": -1}).status_code == 422

    def evaluate():
        response = client.post("/api/alerts/evaluate")
        assert response.status_code == 200
        return response.json()

    assert evaluate()["events"] == []
    quote.update(as_of="2025-01-02", price=110)
    with ThreadPoolExecutor(max_workers=4) as executor:
        assert [len(result["events"]) for result in executor.map(lambda _: evaluate(), range(4))] == [1] * 4
    assert evaluate()["events"][0]["observed_price"] == 110
    quote.update(as_of="2025-01-03", price=90)
    assert len(evaluate()["events"]) == 2
    quote.update(as_of="2025-01-04", price=80)
    assert len(evaluate()["events"]) == 2
    quote.update(as_of="2025-01-05", price=150)
    alerts = evaluate()
    assert len(alerts["events"]) == 3
    assert client.delete(f"/api/alerts/{alerts['alerts'][0]['id']}").status_code == 200
    assert len(client.get("/api/alerts").json()["events"]) == 1


def test_simulated_trades_are_atomic_and_replay_safe(client):
    from uuid import uuid4

    path = "/api/portfolio/trades"
    quote = client.get("/api/stocks/TCS").json()
    buy = {"symbol": "TCS", "side": "buy", "quantity": 3, "request_id": str(uuid4())}
    fill = client.post(path, json=buy)
    assert fill.status_code == 201
    assert (fill.json()["price"], fill.json()["as_of"]) == (quote["price"], quote["as_of"])
    assert client.post(path, json=buy).json() == fill.json()
    assert client.post(path, json={**buy, "quantity": 4}).status_code == 409
    assert client.get("/api/portfolio").json()[0]["quantity"] == 3

    sell = {**buy, "side": "sell", "quantity": 4, "request_id": str(uuid4())}
    assert client.post(path, json=sell).status_code == 409
    assert len(client.get(path).json()) == 1
    sell["quantity"] = 2
    sold = client.post(path, json=sell)
    assert sold.status_code == 201
    assert sold.json()["realized_pl"] == 0
    assert client.get("/api/portfolio").json()[0]["quantity"] == 1
    assert [trade["side"] for trade in client.get(path).json()] == ["sell", "buy"]


def test_automatic_paper_alert_follows_open_position(tmp_path, monkeypatch):
    from uuid import uuid4
    from backend.position_alerts import evaluate_paper

    engine = make_engine(tmp_path / "automatic.sqlite3")
    with authenticated_client(engine) as client:
        path = "/api/position-alerts"
        assert client.post(path, json={"paper": 5, "kite": None}).status_code == 200
        trade = {"symbol": "TCS", "quantity": 1, "side": "buy", "request_id": str(uuid4())}
        assert client.post("/api/portfolio/trades", json=trade).status_code == 201
        [monitor] = client.get(path).json()["monitors"]
        assert monitor["source"] == "Paper"
        evaluate_paper(engine, lambda _: monitor["threshold"] * .99)
        evaluate_paper(engine, lambda _: monitor["threshold"] * .99)
        assert len(client.get(path).json()["events"]) == 1
        assert client.post("/api/portfolio/trades", json={
            **trade, "side": "sell", "request_id": str(uuid4()),
        }).status_code == 201
        assert client.get(path).json()["monitors"] == []
    engine.dispose()


def test_kite_monitor_reads_open_positions_without_trading(tmp_path):
    from backend.database import metadata
    from backend.position_alerts import evaluate_kite, events, monitors, settings

    engine = make_engine(tmp_path / "kite-monitor.sqlite3")
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(settings.insert().values(id=1, kite=5))
    broker = Mock(account="ACCOUNT")
    position = {"tradingsymbol": "TCS", "exchange": "NSE", "product": "MIS", "quantity": 2, "average_price": 100}
    holding = {"tradingsymbol": "INFY", "exchange": "NSE", "discrepancy": False, "quantity": 2,
               "t1_quantity": 0, "used_quantity": 0, "average_price": 100}
    responses = {"/user/profile": {"user_id": "ACCOUNT"}, "/portfolio/holdings": [holding],
                 "/portfolio/positions": {"net": [position]}}
    broker.request.side_effect = responses.__getitem__
    broker.quote.return_value = 94
    evaluate_kite(engine, broker)
    evaluate_kite(engine, broker)
    responses["/portfolio/positions"] = {"net": []}
    evaluate_kite(engine, broker)
    with engine.connect() as connection:
        assert connection.execute(events.select()).all()[0].observed_price == 94
        assert len(connection.execute(events.select()).all()) == 2
        assert [row.source for row in connection.execute(monitors.select())] == ["Kite delivery"]
    broker.submit.assert_not_called()
    assert all(len(call.args) == 1 and not call.kwargs for call in broker.request.call_args_list)
    engine.dispose()


def test_walk_forward_folds_do_not_overlap(client):
    model = client.get("/api/stocks/TCS/model").json()
    results = model["walk_forward"]
    folds = results["folds"]
    assert len(folds) == 4
    assert sum(fold["samples"] for fold in folds) == results["test_samples"]
    assert all(fold["train_target_end"] < fold["test_start"] for fold in folds)
    assert all(a["test_end"] < b["test_start"] for a, b in zip(folds, folds[1:]))
    assert 0 <= results["model"]["balanced_accuracy"] <= 1


def test_alert_health_preserves_success_and_records_interruption(tmp_path, monkeypatch):
    from backend.database import metadata
    from backend import position_alerts as monitoring

    engine = make_engine(tmp_path / "health.sqlite3")
    metadata.create_all(engine)
    clock = [100.0]
    monkeypatch.setattr(monitoring, "time", SimpleNamespace(time=lambda: clock[0]))
    monitoring.record_check(engine, "Paper", "ok")
    clock[0] += 45
    monitoring.record_check(engine, "Paper", "check_failed")
    with engine.connect() as connection:
        record = connection.execute(monitoring.health.select()).mappings().one()
    assert record["last_success"] == 100
    assert record["last_check"] == record["last_interruption"] == 145
    assert record["status"] == "check_failed" and record["interruptions"] == 1
    engine.dispose()


def test_gain_alert_and_review_are_read_only(tmp_path):
    from uuid import uuid4
    from backend.position_alerts import evaluate_paper

    engine = make_engine(tmp_path / "gain-review.sqlite3")
    with authenticated_client(engine) as client:
        path = "/api/position-alerts"
        assert client.post(path, json={"paper": None, "kite": None, "paper_gain": 5}).status_code == 200
        body = {"symbol": "TCS", "side": "buy", "quantity": 3, "request_id": str(uuid4())}
        buy = client.post("/api/portfolio/trades", json=body).json()
        threshold = buy["price"] * 1.05
        evaluate_paper(engine, lambda _: threshold * .999)
        assert not client.get(path).json()["events"]
        evaluate_paper(engine, lambda _: threshold * 1.001)
        evaluate_paper(engine, lambda _: threshold * 1.002)
        data = client.get(path).json()
        assert len(data["events"]) == 1
        assert data["events"][0]["source"] == "Paper (gain)"
        assert data["review"][0]["quantity"] == 3 and data["review"][0]["cost"] == buy["price"]
        assert len(client.get("/api/portfolio/trades").json()) == 1
        assert client.post(path, json={"paper": 10, "kite": None}).json()["paper_gain"] == 5
        assert client.post("/api/portfolio/trades", json={
            **body, "side": "sell", "request_id": str(uuid4()),
        }).status_code == 201
        assert client.get(path).json()["review"] == []
    engine.dispose()
