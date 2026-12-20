"""Pre-open scenario for the synthetic demo, with no external market requests."""
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from market_data import STOCKS, get_history
from ml_engine.panel import enrich, features


def probability(frame, model):
    matrix = frame[model["fields"]].to_numpy(dtype=float)
    z = matrix @ model["weights"] + model["intercept"]
    return 1 / (1 + np.exp(-np.clip(z, -500, 500)))


@lru_cache(maxsize=1)
def scenarios():
    model = json.loads(Path(__file__).with_name("preopen.json").read_text())
    rows = []
    for symbol in STOCKS:
        history = get_history(symbol)
        row = features(history).tail(1)
        if row.empty or row.index[0] != history.date.max():
            return {}
        rows.append(row.assign(symbol=symbol))
    panel = enrich(pd.concat(rows))
    if panel.index.nunique() != 1:
        return {}
    for ticker in ("INDA", "SPY", "QQQ", "EPI"):
        panel[ticker] = 0.
    panel["innovation"] = -panel.basket
    results = {}
    for symbol, score in zip(panel.symbol, probability(panel, model)):
        direction = "up" if score > .5 else "flat_or_down"
        results[symbol] = dict(
            as_of=panel.index[0].date().isoformat(),
            trained_through=model["trained_through"],
            direction=direction if abs(score - .5) >= model["cutoff"] else "skip",
            mode="synthetic_flat_etfs",
        )
    return results
