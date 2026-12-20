"""Synthetic NSE daily history and stale closing quotes from the local cache."""

from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "historical"
STOCKS = [
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN",
    "ITC", "LT", "AXISBANK", "WIPRO", "MARUTI", "SUNPHARMA", "TITAN",
    "NTPC", "POWERGRID", "HINDUNILVR", "BAJFINANCE", "TATASTEEL",
    "ONGC", "ADANIPORTS",
]
NAMES = {
    "RELIANCE":"Reliance Industries", "TCS":"Tata Consultancy Services", "INFY":"Infosys",
    "HDFCBANK":"HDFC Bank", "ICICIBANK":"ICICI Bank", "SBIN":"State Bank of India",
    "ITC":"ITC", "LT":"Larsen & Toubro", "AXISBANK":"Axis Bank", "WIPRO":"Wipro",
    "MARUTI":"Maruti Suzuki India", "SUNPHARMA":"Sun Pharmaceutical Industries",
    "TITAN":"Titan Company", "NTPC":"NTPC", "POWERGRID":"Power Grid Corporation of India",
    "HINDUNILVR":"Hindustan Unilever", "BAJFINANCE":"Bajaj Finance", "TATASTEEL":"Tata Steel",
    "ONGC":"Oil and Natural Gas Corporation", "ADANIPORTS":"Adani Ports and Special Economic Zone",
}
PRICE_COLUMNS = ["open", "high", "low", "close"]
COLUMNS = ["date", *PRICE_COLUMNS, "volume"]
PERIODS = {
    "1mo": pd.DateOffset(months=1),
    "3mo": pd.DateOffset(months=3),
    "6mo": pd.DateOffset(months=6),
    "1y": pd.DateOffset(years=1),
    "2y": pd.DateOffset(years=2),
}


def _normalize_symbol(symbol):
    symbol = symbol.strip().upper()
    if symbol not in STOCKS:
        raise ValueError(f"Unsupported stock: {symbol}")
    return symbol


def clean_history(history):
    """Return valid OHLCV rows in trading-date order, keeping the last valid duplicate."""
    rows = history.reindex(columns=COLUMNS).copy()
    rows["date"] = pd.to_datetime(rows["date"], format="%Y-%m-%d", errors="coerce")
    for column in COLUMNS[1:]:
        rows[column] = pd.to_numeric(rows[column], errors="coerce")

    valid = (
        rows["date"].notna()
        & np.isfinite(rows[COLUMNS[1:]]).all(axis=1)
        & rows[PRICE_COLUMNS].gt(0).all(axis=1)
        & rows["volume"].ge(0)
        & rows["low"].le(rows[["open", "close"]].min(axis=1))
        & rows["high"].ge(rows[["open", "close"]].max(axis=1))
    )
    return (
        rows.loc[valid]
        .drop_duplicates("date", keep="last")
        .sort_values("date")
        .reset_index(drop=True)
    )


def _read_cache(symbol):
    try:
        rows = pd.read_csv(DATA_DIR / f"{symbol}.csv")
    except (OSError, UnicodeError, pd.errors.ParserError, pd.errors.EmptyDataError) as error:
        raise FileNotFoundError(f"Historical data unavailable: {symbol}") from error
    history = clean_history(rows)
    if history.empty:
        raise FileNotFoundError(f"No valid historical data: {symbol}")
    return history, rows


def get_history(symbol, period="max"):
    """Read cached OHLCV. Periods are relative to the last cached session."""
    symbol = _normalize_symbol(symbol)
    if period != "max" and period not in PERIODS:
        raise ValueError(f"Unsupported history period: {period}")

    history, _ = _read_cache(symbol)
    if period != "max":
        cutoff = history["date"].iloc[-1] - PERIODS[period]
        history = history.loc[history["date"] > cutoff].reset_index(drop=True)
    return history


def get_stock_quote(symbol):
    """Return the latest cached session close and mark legacy adjusted prices."""
    symbol = _normalize_symbol(symbol)
    history, raw = _read_cache(symbol)
    latest = history.iloc[-1]
    closes = history["close"].tail(2).to_numpy()
    source = "synthetic_close_cache"
    if "unadjusted_close" in raw:
        date_labels = history["date"].tail(2).dt.strftime("%Y-%m-%d")
        close_rows = raw.drop_duplicates("date", keep="last").set_index("date")
        unadjusted = pd.to_numeric(
            close_rows["unadjusted_close"].reindex(date_labels), errors="coerce",
        ).to_numpy(dtype=float)
        if np.isfinite(unadjusted).all() and (unadjusted > 0).all():
            closes = unadjusted
            source = "synthetic_close_cache"

    change = float((closes[-1] / closes[-2] - 1) * 100) if len(closes) > 1 else None
    return {
        "symbol": symbol,
        "name": NAMES[symbol],
        "price": float(closes[-1]),
        "change_pct": change if change is not None and np.isfinite(change) else None,
        "currency": "INR",
        "as_of": latest["date"].date().isoformat(),
        "source": source,
        "is_stale": True,
    }


def get_all_quotes():
    """Return a quote or an explicit unavailable record for each configured symbol."""
    quotes = []
    for symbol in STOCKS:
        try:
            quotes.append(get_stock_quote(symbol))
        except FileNotFoundError:
            quotes.append({
                "symbol": symbol,
                "name": NAMES[symbol],
                "price": None,
                "change_pct": None,
                "currency": "INR",
                "as_of": None,
                "source": None,
                "is_stale": True,
            })
    return quotes
