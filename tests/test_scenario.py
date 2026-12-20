from market_data import STOCKS
from ml_engine.scenario import scenarios


def test_synthetic_preopen():
    result = scenarios()
    assert set(result) == set(STOCKS)
    for row in result.values():
        assert row["mode"] == "synthetic_flat_etfs"
        assert row["direction"] in ("up", "flat_or_down", "skip")
