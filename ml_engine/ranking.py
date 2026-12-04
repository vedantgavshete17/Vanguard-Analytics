import logging

from market_data import STOCKS, get_history

from ml_engine.indicators import add_indicators
from ml_engine.scoring import calculate_score

logger = logging.getLogger(__name__)

def load_stock_data(symbol):
    """Load validated historical stock data from the shared cache."""
    return get_history(symbol)


def analyze_stock(symbol):
    """
    Analyze one stock and return its indicators,
    technical score and signal.
    """

    symbol = symbol.upper().strip()

    # Step 1: Load historical data
    df = load_stock_data(symbol)

    # Step 2: Calculate indicators
    df = add_indicators(df)

    # Step 3: Calculate technical score
    result = calculate_score(df)

    # Step 4: Get latest trading session
    latest = df.iloc[-1]

    # Step 5: Return standardized result
    return {
        "symbol": symbol,

        "analysis_date": latest["date"].strftime(
            "%Y-%m-%d"
        ),

        "price": round(
            float(latest["close"]), 2
        ),

        "rsi": round(
            float(latest["rsi"]), 2
        ),

        "sma_20": round(
            float(latest["sma_20"]), 2
        ),

        "sma_50": round(
            float(latest["sma_50"]), 2
        ),

        "ema_12": round(
            float(latest["ema_12"]), 2
        ),

        "ema_26": round(
            float(latest["ema_26"]), 2
        ),

        "macd": round(
            float(latest["macd"]), 4
        ),

        "macd_signal": round(
            float(latest["macd_signal"]), 4
        ),

        "volume_ratio": round(
            float(latest["volume_ratio"]), 4
        ),

        "volatility": round(
            float(latest["volatility"]), 6
        ),

        "change_percent": round(
            float(latest["daily_return"]) * 100,
            2
        ),

        "score": result["score"],

        "signal": result["signal"],

        "score_breakdown": result[
            "score_breakdown"
        ],

        "ml_probability": None,

        "method": result["method"]
    }


def rank_stocks(symbols=None):
    """
    Analyze multiple stocks and rank them
    from highest to lowest Vanguard Score.
    """

    if symbols is None:
        symbols = STOCKS

    results = []

    for symbol in symbols:

        try:

            analysis = analyze_stock(symbol)

            results.append(analysis)

        except Exception as error:

            logger.warning(
                "Unable to analyze %s: %s",
                symbol,
                error
            )

    # Sort by score, then symbol for consistent ties
    results.sort(
        key=lambda stock: (
            -stock["score"],
            stock["symbol"]
        )
    )

    # Assign rank to every stock
    for index, stock in enumerate(
        results, start=1
    ):

        stock["rank"] = index

    return results
