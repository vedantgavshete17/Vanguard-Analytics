"""Refresh only the external daily close cache used by experiments.timing."""
from pathlib import Path

import pandas as pd
import yfinance as yf


if __name__ == "__main__":
    root = Path(".venv-benchmark")
    root.mkdir(exist_ok=True)
    end = pd.Timestamp.now(tz="America/New_York").date()
    for ticker in ("INDA", "SPY", "QQQ", "EPI"):
        bars = yf.Ticker(ticker).history(start="2016-12-01", end=str(end), auto_adjust=False)
        if len(bars) < 2000:
            raise ValueError(f"Incomplete history for {ticker}")
        bars.index = bars.index.date
        bars[["Close"]].to_csv(root / f"{ticker}.csv", index_label="date")
