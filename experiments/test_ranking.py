import json
import pandas as pd

from pathlib import Path
from ml_engine.ranking import rank_stocks, STOCKS

# Analyze and rank stocks
results = rank_stocks()

if not results:
    raise RuntimeError(
        "No stocks could be analyzed."
    )

# Convert results into a table
df = pd.DataFrame(results)

columns = [
    "rank",
    "symbol",
    "price",
    "rsi",
    "score",
    "signal"
]

print("=" * 75)

print("VANGUARD ANALYTICS - STOCK RANKINGS")

print("=" * 75)

print(
    df[columns].to_string(index=False)
)

print("=" * 75)

print(
    f"Analyzed {len(results)} of {len(STOCKS)} stocks."
)

# Create output directory
output_dir = Path("data/results")

output_dir.mkdir(
    parents=True,
    exist_ok=True
)

# Save rankings as CSV
df[columns].to_csv(
    output_dir / "stock_rankings.csv",
    index=False
)

# Save complete analysis as JSON
with open(
    output_dir / "stock_rankings.json",
    "w"
) as file:

    json.dump(
        results,
        file,
        indent=4,
        allow_nan=False
    )

print("\nResults saved successfully.")
