"""NSE daily history and delayed closing quotes from the local cache."""

from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "historical"
STOCKS = [
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN",
    "ITC", "LT", "AXISBANK", "WIPRO", "MARUTI", "SUNPHARMA", "TITAN",
    "NTPC", "POWERGRID", "HINDUNILVR", "BAJFINANCE", "TATASTEEL",
    "ONGC", "ADANIPORTS",
]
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
    source = "yahoo_finance_adjusted_close_cache"
    if "unadjusted_close" in raw:
        date_labels = history["date"].tail(2).dt.strftime("%Y-%m-%d")
        close_rows = raw.drop_duplicates("date", keep="last").set_index("date")
        unadjusted = pd.to_numeric(
            close_rows["unadjusted_close"].reindex(date_labels), errors="coerce",
        ).to_numpy(dtype=float)
        if np.isfinite(unadjusted).all() and (unadjusted > 0).all():
            closes = unadjusted
            source = "yahoo_finance_close_cache"

    change = float((closes[-1] / closes[-2] - 1) * 100) if len(closes) > 1 else None
    return {
        "symbol": symbol,
        "name": None,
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
                "name": None,
                "price": None,
                "change_pct": None,
                "currency": "INR",
                "as_of": None,
                "source": None,
                "is_stale": True,
            })
    return quotes


def refresh_cache(symbols=None):
    """Fetch completed daily candles. Keep each old cache if its refresh fails."""
    import yfinance as yf

    selected = [_normalize_symbol(symbol) for symbol in (STOCKS if symbols is None else symbols)]
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    today = pd.Timestamp.now(tz="Asia/Kolkata").date()
    failures = {}
    for symbol in selected:
        temporary_path = None
        try:
            candles = yf.Ticker(f"{symbol}.NS").history(
                period="2y", interval="1d", auto_adjust=False, raise_errors=True
            )
            candles = candles.reset_index()
            candles.columns = candles.columns.str.lower()
            candles["date"] = pd.to_datetime(candles["date"]).dt.strftime("%Y-%m-%d")
            raw_closes = candles.drop_duplicates("date", keep="last").set_index("date")["close"]
            adjustment = candles["adj close"] / candles["close"]
            candles[PRICE_COLUMNS] = candles[PRICE_COLUMNS].mul(adjustment, axis=0)
            history = clean_history(candles)
            history["unadjusted_close"] = history["date"].dt.strftime("%Y-%m-%d").map(raw_closes)
            history = history.loc[history["date"] < pd.Timestamp(today)]
            if len(history) < 50:
                raise ValueError("Provider returned fewer than 50 valid completed sessions")
            with NamedTemporaryFile(dir=DATA_DIR, suffix=".tmp", delete=False) as temporary:
                temporary_path = Path(temporary.name)
            history.to_csv(temporary_path, index=False, date_format="%Y-%m-%d")
            temporary_path.replace(DATA_DIR / f"{symbol}.csv")
        except Exception as error:
            failures[symbol] = str(error)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
    return failures
