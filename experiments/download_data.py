import yfinance as yf
from pathlib import Path

# NSE stock symbol on Yahoo Finance
symbol = "RELIANCE.NS"

# Download two years of daily historical data
df = yf.Ticker(symbol).history(
    period="2y",
    interval="1d",
    auto_adjust=True
)

# Check whether data was downloaded
if df.empty:
    raise RuntimeError("No stock data received.")

# Keep only the required columns
df = df[["Open", "High", "Low", "Close", "Volume"]]

# Convert column names to lowercase
df.columns = df.columns.str.lower()

# Convert the date index into a normal column
df = df.reset_index()

df.columns = df.columns.str.lower()
df["date"] = df["date"].dt.strftime("%Y-%m-%d")

# Create the output directory
output_dir = Path("data/historical")
output_dir.mkdir(parents=True, exist_ok=True)

# Save historical data
output_file = output_dir / "RELIANCE.csv"
df.to_csv(output_file, index=False)

# Display results
print("Data downloaded successfully!")
print("Total rows:", len(df))
print(df.head())
print("Saved to:", output_file)
