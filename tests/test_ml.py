import pandas as pd
import pytest

from ml_engine.scoring import (
    classify_signal,
    calculate_rsi_score,
    calculate_stability_score,
    calculate_score
)


def test_signal_classification():

    assert classify_signal(90) == "Strong Bullish"

    assert classify_signal(65) == "Bullish"

    assert classify_signal(50) == "Neutral"

    assert classify_signal(30) == "Bearish"

    assert classify_signal(10) == "Strong Bearish"


def test_rsi_score():

    assert calculate_rsi_score(62) == 25

    assert calculate_rsi_score(50) == 15

    assert calculate_rsi_score(25) == 5


def test_stability_score():

    assert calculate_stability_score(0.008) == 15

    assert calculate_stability_score(0.018) == 12

    assert calculate_stability_score(0.05) == 0


def test_complete_score():

    df = pd.DataFrame([{
        "close": 1450,
        "sma_20": 1435,
        "sma_50": 1405,
        "rsi": 62,
        "macd": 12.4,
        "macd_signal": 9.8,
        "volume_ratio": 1.3,
        "daily_return": 0.012,
        "volatility": 0.018
    }])

    result = calculate_score(df)

    assert result["score"] == 94

    assert result["signal"] == "Strong Bullish"

    assert 0 <= result["score"] <= 100

    assert sum(
        result["score_breakdown"].values()
    ) == result["score"]


def test_empty_data():

    df = pd.DataFrame()

    with pytest.raises(ValueError):

        calculate_score(df)


def test_missing_indicators():

    df = pd.DataFrame([{
        "close": 1450
    }])

    with pytest.raises(ValueError):

        calculate_score(df)


def test_invalid_rsi():

    df = pd.DataFrame([{
        "close": 1450,
        "sma_20": 1435,
        "sma_50": 1405,
        "rsi": 150,
        "macd": 12.4,
        "macd_signal": 9.8,
        "volume_ratio": 1.3,
        "daily_return": 0.012,
        "volatility": 0.018
    }])

    with pytest.raises(ValueError):

        calculate_score(df)
