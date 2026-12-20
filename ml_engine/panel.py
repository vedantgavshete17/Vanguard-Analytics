import numpy as np
import pandas as pd

from ml_engine.indicators import add_indicators


def features(history):
    bars = add_indicators(history).set_index("date")
    c = bars.close
    x = pd.DataFrame(dict(
        momentum=c.pct_change(5), day=c.pct_change(), week3=c.pct_change(15),
        rsi=bars.rsi, macd=bars.macd_histogram / c, volume=bars.volume_ratio,
        trend=c / bars.sma_50 - 1, volatility=bars.volatility,
        gap=bars.open / c.shift() - 1, intraday=c / bars.open - 1,
        spread=(bars.high - bars.low) / c,
        zscore=(c - bars.sma_20) / c.rolling(20).std(),
    ))
    x["next_return"] = c.shift(-1) / c - 1
    x["target_date"] = c.index.to_series().shift(-1)
    return x.replace([np.inf, -np.inf], np.nan).dropna(subset=x.columns[:-2])


def enrich(panel):
    # Canonical order keeps bootstraps stable even when the latest bars change.
    panel = panel.sort_values(["date", "symbol"]).copy()
    daily = panel.groupby(level=0)
    panel["basket"] = daily.day.transform("mean")
    panel["relative"] = panel.day - panel.basket
    panel["breadth"] = panel.day.gt(0).groupby(level=0).transform("mean")
    panel["dispersion"] = daily.day.transform("std").fillna(0)
    panel["relative_gap"] = panel.gap - daily.gap.transform("mean")
    panel["relative_intraday"] = panel.intraday - daily.intraday.transform("mean")
    panel["relative_week"] = panel.momentum - daily.momentum.transform("mean")
    panel["rank"] = daily.day.rank(pct=True)
    panel["shock"] = panel.relative / panel.volatility.clip(lower=.001)
    panel["body"] = panel.intraday / panel.spread.clip(lower=.001)
    panel["turnover_shock"] = panel.shock * np.log1p(panel.volume)
    panel["weekday"] = panel.index.day_of_week
    return panel
