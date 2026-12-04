import pandas as pd
import matplotlib.pyplot as plt

from ml_engine.indicators import add_indicators

df = pd.read_csv(
    "data/historical/RELIANCE.csv"
)

df = add_indicators(df)

# Display the latest 120 trading sessions
df = df.tail(120)

# Plot stock price and moving averages
plt.figure(figsize=(12, 6))

plt.plot(
    df["date"],
    df["close"],
    label="Closing Price"
)

plt.plot(
    df["date"],
    df["sma_20"],
    label="SMA 20"
)

plt.plot(
    df["date"],
    df["sma_50"],
    label="SMA 50"
)

plt.title("Vanguard Analytics - RELIANCE Trend")
plt.xlabel("Date")
plt.ylabel("Price (INR)")
plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()

# Plot RSI
plt.figure(figsize=(12, 4))

plt.plot(
    df["date"],
    df["rsi"],
    label="RSI"
)

plt.axhline(70, linestyle="--", label="Overbought")
plt.axhline(30, linestyle="--", label="Oversold")

plt.ylim(0, 100)
plt.title("Relative Strength Index")
plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()

plt.show()
