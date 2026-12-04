import pandas as pd
import matplotlib.pyplot as plt

df = pd.read_csv(
    "data/results/stock_rankings.csv"
)

# Select the top 10 ranked stocks
df = df.head(10)

# Reverse order for horizontal chart
df = df.iloc[::-1]

plt.figure(figsize=(11, 6))

bars = plt.barh(
    df["symbol"],
    df["score"]
)

# Display score beside each bar
for bar, score in zip(
    bars, df["score"]
):

    plt.text(
        score + 1,
        bar.get_y() + bar.get_height() / 2,
        str(score),
        va="center"
    )

plt.axvline(
    75,
    linestyle="--",
    label="Strong Bullish Threshold"
)

plt.axvline(
    60,
    linestyle=":",
    label="Bullish Threshold"
)

plt.title(
    "Vanguard Analytics - Top 10 Ranked Stocks"
)

plt.xlabel("Vanguard Technical Score")

plt.xlim(0, 110)

plt.legend()

plt.tight_layout()

plt.savefig(
    "data/results/stock_ranking_chart.png",
    dpi=200
)

plt.show()
