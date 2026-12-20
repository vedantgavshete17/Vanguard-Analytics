import pandas as pd
import pytest

pytest.importorskip("xgboost")
pytest.importorskip("sklearn")

from experiments.benchmark import enrich, features, windows
from market_data import get_history


def test_features_do_not_look_ahead():
    bars = get_history("TCS")
    past = features(bars.iloc[:-10])
    assert pd.isna(past.target_date.iloc[-1])
    pd.testing.assert_frame_equal(past.iloc[:, :-2], features(bars).loc[past.index].iloc[:, :-2])


def test_time_boundaries():
    panel = features(get_history("TCS")).dropna()
    end = None
    for train, test in windows(panel):
        assert train.target_date.max() < test.index.min()
        assert end is None or end < test.index.min()
        end = test.target_date.max()
    assert end == panel.target_date.max()


def test_panel_order_and_future_bars():
    rows = pd.concat([features(get_history(s)).assign(symbol=s) for s in ("TCS", "INFY")])
    expected = enrich(rows)
    pd.testing.assert_frame_equal(expected, enrich(rows.sample(frac=1, random_state=12)))
    cutoff = expected.index.unique()[-10]
    pd.testing.assert_frame_equal(expected.loc[:cutoff], enrich(rows[rows.index <= cutoff]))
    assert expected.groupby(level=0).relative.sum().abs().max() < 1e-12


def test_overnight_excludes_same_day_and_handles_holidays():
    from experiments.timing import overnight
    prices = pd.DataFrame({"INDA": [100, 105, 110, 999]},
                          index=pd.to_datetime(["2026-01-08", "2026-01-09",
                                               "2026-01-12", "2026-01-14"]))
    panel = pd.DataFrame({"basket": [0., 0., 0.]},
                         index=pd.to_datetime(["2026-01-09", "2026-01-12", "2026-01-13"]))
    dates = pd.to_datetime(["2026-01-12", "2026-01-13", "2026-01-14"])
    assert overnight(panel, prices, dates).INDA.tolist() == pytest.approx([.05, 110/105-1, 0])
    with pytest.raises(ValueError):
        overnight(panel, prices, panel.index)
