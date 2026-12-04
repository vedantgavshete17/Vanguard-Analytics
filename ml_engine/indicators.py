import pandas as pd
import numpy as np


def calculate_rsi(df, period=14):
    """
    Calculate Relative Strength Index.
    Uses Wilder-style exponential smoothing.
    """

    delta = df["close"].diff()

    gains = delta.clip(lower=0)
    losses = -delta.clip(upper=0)

    average_gain = gains.ewm(
        alpha=1 / period,
        adjust=False,
        min_periods=period
    ).mean()

    average_loss = losses.ewm(
        alpha=1 / period,
        adjust=False,
        min_periods=period
    ).mean()

    rs = average_gain / average_loss

    rsi = 100 - (100 / (1 + rs))

    # Handle special cases
    rsi = rsi.mask(
        (average_loss == 0) & (average_gain > 0),
        100
    )

    rsi = rsi.mask(
        (average_gain == 0) & (average_loss > 0),
        0
    )

    rsi = rsi.mask(
        (average_gain == 0) & (average_loss == 0),
        50
    )

    return rsi


def calculate_sma(df, period):
    """
    Calculate Simple Moving Average.
    """
    return df["close"].rolling(period).mean()


def calculate_ema(df, period):
    """
    Calculate Exponential Moving Average.
    """
    return df["close"].ewm(
        span=period,
        adjust=False,
        min_periods=period
    ).mean()


def calculate_macd(df):
    """
    Calculate MACD, signal line and histogram.
    """

    ema_12 = calculate_ema(df, 12)
    ema_26 = calculate_ema(df, 26)

    macd = ema_12 - ema_26

    signal = macd.ewm(
        span=9,
        adjust=False,
        min_periods=9
    ).mean()

    histogram = macd - signal

    return macd, signal, histogram


def calculate_volume_ratio(df, period=20):
    """
    Compare current volume with the previous
    20 trading sessions' average volume.
    """

    average_volume = (
        df["volume"]
        .shift(1)
        .rolling(period)
        .mean()
    )

    average_volume = average_volume.replace(
        0, np.nan
    )

    return df["volume"] / average_volume


def calculate_volatility(df, period=20):
    """
    Calculate rolling daily return volatility.
    """

    daily_returns = df["close"].pct_change(
        fill_method=None
    )

    return daily_returns.rolling(period).std()


def add_indicators(df):
    """
    Accept historical OHLCV data and return
    the dataset with all technical indicators.
    """

    df = df.copy()

    required_columns = [
        "date", "open", "high",
        "low", "close", "volume"
    ]

    missing = [
        col for col in required_columns
        if col not in df.columns
    ]

    if missing:
        raise ValueError(
            f"Missing columns: {missing}"
        )

    # Clean and sort historical data
    df["date"] = pd.to_datetime(
        df["date"], errors="coerce"
    )

    numeric_columns = [
        "open", "high", "low",
        "close", "volume"
    ]

    for col in numeric_columns:
        df[col] = pd.to_numeric(
            df[col], errors="coerce"
        )

    df = df.dropna(subset=required_columns)

    df = df[
        (df["close"] > 0) &
        (df["volume"] >= 0)
    ]

    df = (
        df.sort_values("date")
        .drop_duplicates(subset="date")
        .reset_index(drop=True)
    )

    if len(df) < 50:
        raise ValueError(
            "At least 50 trading sessions are required."
        )

    # Calculate moving averages
    df["sma_20"] = calculate_sma(df, 20)
    df["sma_50"] = calculate_sma(df, 50)

    df["ema_12"] = calculate_ema(df, 12)
    df["ema_26"] = calculate_ema(df, 26)

    # Calculate RSI
    df["rsi"] = calculate_rsi(df)

    # Calculate MACD
    (
        df["macd"],
        df["macd_signal"],
        df["macd_histogram"]
    ) = calculate_macd(df)

    # Calculate volume ratio
    df["volume_ratio"] = (
        calculate_volume_ratio(df)
    )

    # Calculate daily return
    df["daily_return"] = df["close"].pct_change(
        fill_method=None
    )

    # Calculate volatility
    df["volatility"] = (
        calculate_volatility(df)
    )

    # Replace invalid infinite values
    df = df.replace(
        [np.inf, -np.inf], np.nan
    )

    return df
