import pandas as pd
import pytest
from datetime import datetime
import market_data
from market_data import overview
from market_data.authorized import validate_export


def test_clock_and_source():
    assert overview.session(datetime(2026, 12, 20, 11, tzinfo=overview.IST)).startswith(
        "Outside"
    )
    assert overview.session(datetime(2026, 12, 21, 11, tzinfo=overview.IST)).startswith(
        "Within"
    )
    result = overview.Overview().read()
    assert result["mode"] == "synthetic" and result["checked_ist"].endswith("+05:30")
    assert len(result["rows"]) == 20 and not result["missing"]
    t = result["rows"]["TCS"]
    assert t["name"] == "Tata Consultancy Services"
    assert t["change"] == pytest.approx(t["close"] - t["previous"])
    assert t["pct"] == pytest.approx(market_data.get_stock_quote("TCS")["change_pct"])
    assert t["score"] == sum(t["score_breakdown"].values())
    assert t["macd_histogram"] == pytest.approx(t["macd"] - t["macd_signal"])


def test_retry(monkeypatch):
    cache = overview.Overview()
    clock = [1]
    monkeypatch.setattr(overview, "monotonic", lambda: clock[0])
    first = cache.read()

    def fail(s):
        raise FileNotFoundError

    monkeypatch.setattr(overview, "snapshot", fail)
    assert not cache.read(True)["missing"]
    clock[0] += cache.interval
    stale = cache.read()
    assert stale["retained"] and stale["rows"] == first["rows"]
    assert stale["checked_ist"] == first["checked_ist"]
    cache.read(True)
    assert cache.failures == 1
    clock[0] += 16
    cache.read()
    assert cache.failures == 2 and cache.next_check == clock[0] + 30


def test_research_isolated(tmp_path, monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    path = tmp_path / "TCS.NS.csv"
    sample = market_data.get_history("TCS").head(10).copy()
    sample["symbol"] = "TCS.NS"
    sample["adjusted_close"] = sample.close / 2
    sample.to_csv(path, index=False)
    result = validate_export(path, "TCS", sample.date, adjusted=True)
    assert result.open.iloc[-1] == pytest.approx(sample.open.iloc[-1] / 2)
    assert market_data.get_stock_quote("TCS")["price"] == 100
    with pytest.raises(ValueError):
        validate_export(path, "TCS", sample.date[:-1])
    with pytest.raises(ValueError):
        validate_export(path, "INFY", sample.date)
    pd.concat([sample, sample.tail(1)]).to_csv(path, index=False)
    with pytest.raises(ValueError):
        validate_export(path, "TCS", sample.date)
    monkeypatch.setenv("PORT", "8080")
    with pytest.raises(PermissionError):
        validate_export(path, "TCS", sample.date)
