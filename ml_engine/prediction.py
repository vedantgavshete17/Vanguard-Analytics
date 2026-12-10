"""Evaluate a small directional classifier against a training-only baseline."""

import pandas as pd


def fit_direction(samples):
    target = samples["next_return"].gt(0)
    midpoint = samples["momentum"].median()
    rates = target.groupby(samples["momentum"].gt(midpoint)).mean()
    return midpoint, {group: bool(rate > 0.5) for group, rate in rates.items()}, bool(target.mean() > 0.5)


def walk_forward(samples, folds=4):
    # Expanding training windows and nonoverlapping tests over the last 40%.
    start = len(samples) * 3 // 5
    blocks = []
    predictions, outcomes, baselines = [], [], []
    for index in range(folds):
        left = start + (len(samples) - start) * index // folds
        right = start + (len(samples) - start) * (index + 1) // folds
        test = samples.iloc[left:right]
        train = samples.loc[samples["target_date"] < test.index[0]]
        pivot, classes, baseline = fit_direction(train)
        predicted = test["momentum"].gt(pivot).map(classes).fillna(baseline)
        actual = test["next_return"].gt(0)
        predictions.extend(predicted.tolist())
        outcomes.extend(actual.tolist())
        baselines.extend([baseline] * len(test))
        blocks.append({
            "train_target_end": train["target_date"].iloc[-1].date().isoformat(),
            "test_start": test.index[0].date().isoformat(),
            "test_end": test.index[-1].date().isoformat(),
            "samples": len(test),
            "accuracy": float(predicted.eq(actual).mean()),
            "baseline_accuracy": float(actual.eq(baseline).mean()),
        })

    def metrics(guesses):
        pairs = list(zip(guesses, outcomes))
        recalls = [
            sum(guess == target for guess, target in pairs if target == label) / outcomes.count(label)
            for label in (True, False) if label in outcomes
        ]
        return {
            "accuracy": sum(guess == target for guess, target in pairs) / len(outcomes),
            "balanced_accuracy": sum(recalls) / 2 if len(recalls) == 2 else None,
        }

    return {
        "folds": blocks, "test_samples": len(outcomes),
        "model": metrics(predictions), "baseline": metrics(baselines),
    }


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
        "walk_forward": walk_forward(samples),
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
