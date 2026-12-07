"""Evaluate a small directional classifier against a training-only baseline."""

import pandas as pd


def fit_direction(samples):
    target = samples["next_return"].gt(0)
    midpoint = samples["momentum"].median()
    rates = target.groupby(samples["momentum"].gt(midpoint)).mean()
    return midpoint, {group: bool(rate > 0.5) for group, rate in rates.items()}, bool(target.mean() > 0.5)


def evaluate_direction(history):
    """Use five-session momentum to classify whether the next close rises."""
    close = history.set_index("date")["close"]
    dates = pd.Series(close.index, index=close.index)
    momentum = close.pct_change(periods=5)
    samples = pd.DataFrame({
        "momentum": momentum,
        "next_return": close.shift(-1) / close - 1,
        "target_date": dates.shift(-1),
    }).dropna()
    if len(samples) < 100:
        return {"status": "unavailable", "reason": "At least 100 labeled sessions are required."}

    split = int(len(samples) * 0.8)
    test = samples.iloc[split:]
    # The label for the prior session becomes known only on the first test date.
    train = samples.loc[samples["target_date"] < test.index[0]]
    if train["next_return"].gt(0).nunique() < 2:
        return {"status": "unavailable", "reason": "Training requires both target classes."}

    pivot, classes, baseline = fit_direction(train)
    test_target = test["next_return"].gt(0)
    predictions = test["momentum"].gt(pivot).map(classes).fillna(baseline)

    # Refit for the next-session prediction using only labels known at the latest cached close.
    current_pivot, current_classes, current_baseline = fit_direction(samples)
    rises = current_classes.get(bool(momentum.iloc[-1] > current_pivot), current_baseline)
    return {
        "status": "ok",
        "model": "two_bin_momentum",
        "forecast": {
            "direction": "up" if rises else "flat_or_down",
            "as_of": close.index[-1].date().isoformat(),
            "train_samples": len(samples),
        },
        "accuracy": float(predictions.eq(test_target).mean()),
        "baseline_accuracy": float(test_target.eq(baseline).mean()),
        "train_samples": len(train),
        "test_samples": len(test),
        "train_end": train["target_date"].iloc[-1].date().isoformat(),
        "test_start": test.index[0].date().isoformat(),
        "test_end": test.index[-1].date().isoformat(),
        "target_end": test["target_date"].iloc[-1].date().isoformat(),
    }
