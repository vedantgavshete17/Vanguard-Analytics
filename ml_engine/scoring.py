import numpy as np
import pandas as pd


def calculate_trend_score(row):
    score = 0
    if row["close"] > row["sma_20"]:
        score += 10
    if row["close"] > row["sma_50"]:
        score += 10
    if row["sma_20"] > row["sma_50"]:
        score += 5
    return score


def calculate_rsi_score(rsi):
    if rsi < 30:
        return 5
    elif rsi < 45:
        return 10
    elif rsi < 55:
        return 15
    elif rsi <= 70:
        return 25
    elif rsi <= 80:
        return 18
    else:
        return 10


def calculate_macd_score(row):
    score = 0
    if row["macd"] > row["macd_signal"]:
        score += 12
    if row["macd"] > 0:
        score += 8
    return score


def calculate_volume_score(row):
    daily_return = row["daily_return"]
    volume_ratio = row["volume_ratio"]

    if daily_return > 0:
        if volume_ratio >= 1.5:
            return 15
        elif volume_ratio >= 1.2:
            return 12
        elif volume_ratio >= 0.8:
            return 8
        else:
            return 5
    elif daily_return == 0:
        return 5
    else:
        if volume_ratio >= 1.2:
            return 0
        else:
            return 3


def calculate_stability_score(volatility):
    if volatility <= 0.01:
        return 15
    elif volatility <= 0.02:
        return 12
    elif volatility <= 0.03:
        return 8
    elif volatility <= 0.04:
        return 4
    else:
        return 0


def classify_signal(score):
    if score >= 75:
        return "Strong Bullish"
    elif score >= 60:
        return "Bullish"
    elif score >= 40:
        return "Neutral"
    elif score >= 25:
        return "Bearish"
    else:
        return "Strong Bearish"


def calculate_score(df):
    required_columns = [
        "close",
        "sma_20",
        "sma_50",
        "rsi",
        "macd",
        "macd_signal",
        "volume_ratio",
        "daily_return",
        "volatility",
    ]

    missing = [col for col in required_columns if col not in df.columns]
    if missing:
        raise ValueError(f"Missing indicators: {missing}")

    if df.empty:
        raise ValueError("DataFrame is empty.")

    latest = df.iloc[-1]

    for col in required_columns:
        if pd.isna(latest[col]):
            raise ValueError(f"Indicator unavailable: {col}")
        if not np.isfinite(latest[col]):
            raise ValueError(f"Invalid indicator: {col}")

    if not 0 <= latest["rsi"] <= 100:
        raise ValueError("RSI must be between 0 and 100.")
    if latest["volatility"] < 0:
        raise ValueError("Volatility cannot be negative.")
    if latest["volume_ratio"] < 0:
        raise ValueError("Volume ratio cannot be negative.")

    trend = calculate_trend_score(latest)
    rsi = calculate_rsi_score(latest["rsi"])
    macd = calculate_macd_score(latest)
    volume = calculate_volume_score(latest)
    stability = calculate_stability_score(latest["volatility"])

    total = trend + rsi + macd + volume + stability
    signal = classify_signal(total)

    return {
        "score": int(total),
        "signal": signal,
        "score_breakdown": {
            "trend": int(trend),
            "rsi": int(rsi),
            "macd": int(macd),
            "volume": int(volume),
            "stability": int(stability),
        },
        "method": "technical_scoring",
    }