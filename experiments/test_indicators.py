import pandas as pd

from ml_engine.indicators import add_indicators

# Load historical stock data
df = pd.read_csv(
    "data/historical/RELIANCE.csv"
)

# Calculate all technical indicators
df = add_indicators(df)

# Select the latest trading session
latest = df.iloc[-1]

print("=" * 45)
print("VANGUARD ANALYTICS - STOCK ANALYSIS")
print("=" * 45)

print("Stock: RELIANCE")
print("Date:", latest["date"])
print(f"Closing Price: Rs. {latest['close']:.2f}")
print(f"SMA 20: {latest['sma_20']:.2f}")
print(f"SMA 50: {latest['sma_50']:.2f}")
print(f"EMA 12: {latest['ema_12']:.2f}")
print(f"EMA 26: {latest['ema_26']:.2f}")
print(f"RSI: {latest['rsi']:.2f}")
print(f"MACD: {latest['macd']:.2f}")
print(f"MACD Signal: {latest['macd_signal']:.2f}")
print(f"Volume Ratio: {latest['volume_ratio']:.2f}")
print(f"Volatility: {latest['volatility'] * 100:.2f}%")

# Save processed data
df.to_csv(
    "data/historical/RELIANCE_analyzed.csv",
    index=False
)

print("=" * 45)
print("Technical analysis completed.")
