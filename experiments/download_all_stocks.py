import yfinance as yf
import pandas as pd
import time

from pathlib import Path
from experiments.stock_universe import STOCKS

output_dir = Path("data/historical")
output_dir.mkdir(parents=True, exist_ok=True)

successful = []
failed = []

for symbol in STOCKS:

    try:

        print(f"Downloading {symbol}...")

        ticker = yf.Ticker(symbol + ".NS")

        df = ticker.history(
            period="2y",
            interval="1d",
            auto_adjust=True
        )

        if df.empty:
            raise ValueError("No data received.")

        df = df[
            ["Open", "High", "Low", "Close", "Volume"]
        ]

        df = df.reset_index()

        df.columns = df.columns.str.lower()

        # Exclude today's potentially incomplete candle
        today = pd.Timestamp.now(
            tz="Asia/Kolkata"
        ).date()

        df = df[
            df["date"].dt.date < today
        ].copy()

        df["date"] = df["date"].dt.strftime(
            "%Y-%m-%d"
        )

        if len(df) < 50:
            raise ValueError("Insufficient history.")

        file_path = output_dir / f"{symbol}.csv"

        df.to_csv(
            file_path,
            index=False
        )

        successful.append(symbol)

        print(
            f"SUCCESS: {symbol} - {len(df)} rows"
        )

    except Exception as error:

        failed.append(symbol)

        print(
            f"FAILED: {symbol} - {error}"
        )

    time.sleep(1)

print("\n" + "=" * 45)

print("DOWNLOAD SUMMARY")

print("Successful:", len(successful))
print("Failed:", len(failed))

print("Failed stocks:", failed)

print("=" * 45)
