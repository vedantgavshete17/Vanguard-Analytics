"""Download adjusted daily bars into a separate, ignored research directory."""
from pathlib import Path

import pandas as pd
import yfinance as yf

from market_data import STOCKS


if __name__ == "__main__":
    root = Path(".venv-benchmark/history")
    root.mkdir(parents=True, exist_ok=True)
    end = pd.Timestamp.now(tz="Asia/Kolkata").date()
    for symbol in STOCKS:
        bars = yf.Ticker(symbol + ".NS").history(
            start=str(end.replace(year=end.year - 10)), end=str(end),
            auto_adjust=True,
        )
        bars.columns = bars.columns.str.lower()
        bars.index = bars.index.date
        if len(bars) < 1000:
            raise ValueError(f"Insufficient history for {symbol}")
        bars[["open", "high", "low", "close", "volume"]].to_csv(
            root / f"{symbol}.csv", index_label="date"
        )
