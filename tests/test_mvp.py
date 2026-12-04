import json
import sys
from concurrent.futures import ThreadPoolExecutor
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


@pytest.fixture
def client(tmp_path):
    engine = make_engine(tmp_path / "test.sqlite3")
    with TestClient(backend.create_app(engine)) as test_client:
        yield test_client
    engine.dispose()


def test_market_contract_and_dashboard(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    assert "/api/stocks/{symbol}/history" in client.get("/openapi.json").json()["paths"]
    assert client.get("/docs").status_code == 200
    assert "NSE workspace" in client.get("/").text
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


def test_watchlist_portfolio_and_restart(tmp_path):
    database = tmp_path / "persistent.sqlite3"
    engine = make_engine(database)
    with TestClient(backend.create_app(engine)) as client:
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
    with TestClient(backend.create_app(engine)) as client:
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
