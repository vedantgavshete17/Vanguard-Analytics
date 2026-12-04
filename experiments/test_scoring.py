import pandas as pd

from ml_engine.indicators import add_indicators
from ml_engine.scoring import calculate_score

# Load historical data
df = pd.read_csv(
    "data/historical/RELIANCE.csv"
)

# Calculate technical indicators
df = add_indicators(df)

# Calculate Vanguard Score
result = calculate_score(df)

# Display results
print("=" * 45)
print("VANGUARD TECHNICAL SCORE")
print("=" * 45)

print("Stock: RELIANCE")
print("Analysis Date:", df.iloc[-1]["date"])

print("\nScore Breakdown:")

print(
    "Trend:",
    result["score_breakdown"]["trend"],
    "/ 25"
)

print(
    "RSI:",
    result["score_breakdown"]["rsi"],
    "/ 25"
)

print(
    "MACD:",
    result["score_breakdown"]["macd"],
    "/ 20"
)

print(
    "Volume:",
    result["score_breakdown"]["volume"],
    "/ 15"
)

print(
    "Stability:",
    result["score_breakdown"]["stability"],
    "/ 15"
)

print("-" * 45)

print("Final Score:", result["score"], "/ 100")
print("Signal:", result["signal"])

print("=" * 45)
