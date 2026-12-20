"""Run with python -m experiments.benchmark [directory of adjusted OHLCV files]."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, precision_recall_fscore_support
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from market_data import STOCKS
from ml_engine.panel import features, enrich
from ml_engine.prediction import fit_direction


def windows(panel):
    dates = panel.index.unique().sort_values()
    # Three expanding validation folds, then the historical comparison period.
    for left, right in ((50, 60), (60, 70), (70, 80), (80, 100)):
        block = dates[len(dates)*left//100:len(dates)*right//100]
        train = panel[panel.target_date < block[0]]
        test = panel[panel.index.isin(block)]
        if right < 100:
            test = test[test.target_date < dates[len(dates)*right//100]]
        yield train, test


def predict(train, test):
    cols = train.columns.difference(["symbol", "next_return", "target_date"])
    y = (train.next_return > 0).astype(int)
    base = cols.difference(["breadth", "dispersion", "relative_gap", "relative_intraday",
                            "relative_week", "rank", "shock", "body", "turnover_shock", "weekday"])
    models = {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(alpha=20)),
        "forest": RandomForestClassifier(n_estimators=100, max_depth=6,
                                         min_samples_leaf=80, random_state=42, n_jobs=2),
        "xgb": XGBClassifier(n_estimators=80, learning_rate=0.05, max_depth=3,
                             min_child_weight=30, random_state=42, n_jobs=2),
        "relative_forest": RandomForestClassifier(n_estimators=160, max_depth=8,
                            max_features="sqrt", min_samples_leaf=90, random_state=42, n_jobs=2),
        "relative_boost": XGBClassifier(n_estimators=140, learning_rate=.035, max_depth=2,
                            reg_lambda=15, min_child_weight=60, random_state=42, n_jobs=2),
    }
    scores = pd.DataFrame(index=range(len(test)))
    for name, model in models.items():
        inputs = cols if name.startswith("relative_") else base
        model.fit(train[inputs], y)
        scores[name] = model.predict_proba(test[inputs])[:, 1]
    scores["ensemble"] = scores[["logistic", "forest", "xgb"]].mean(axis=1)
    scores["blend"] = scores[["relative_forest", "relative_boost"]].mean(axis=1)
    for symbol, positions in test.groupby("symbol").indices.items():
        pivot, classes, majority = fit_direction(train[train.symbol == symbol])
        scores.loc[positions, "majority"] = int(majority)
        scores.loc[positions, "current"] = test.iloc[positions].momentum.gt(pivot).map(
            classes).astype(int).to_numpy()
    scores["actual"] = test.next_return.gt(0).where(test.next_return.notna()).to_numpy()
    return scores


def report(scores):
    y = scores.actual
    for name in scores.columns.drop("actual"):
        guess = scores[name] > 0.5
        p, r, f, _ = precision_recall_fscore_support(y, guess, average="binary", zero_division=0)
        print(name, *(round(v*100, 3) for v in (
            accuracy_score(y, guess), balanced_accuracy_score(y, guess), p, r, f)))


def weekly_interval(scores, dates, candidate, reference):
    """Paired bootstrap of complete calendar-week clusters, keeping stocks together."""
    correct = scores[[candidate, reference]].gt(.5).eq(scores.actual, axis=0).astype(int)
    delta = correct[candidate] - correct[reference]
    weeks = delta.groupby(dates.to_period("W")).agg(["sum", "size"]).to_numpy()
    draws = np.random.default_rng(42).integers(len(weeks), size=(5000, len(weeks)))
    totals = weeks[draws].sum(axis=1)
    return np.percentile(100 * totals[:, 0] / totals[:, 1], [2.5, 97.5])


def run(root):
    panel = enrich(pd.concat([features(pd.read_csv(root / f"{s}.csv")).assign(symbol=s)
                              for s in STOCKS]))
    latest = panel[panel.index == panel.index.max()]
    panel = panel.dropna()
    folds = list(windows(panel))
    validation = pd.concat([predict(a, b) for a, b in folds[:-1]], ignore_index=True)
    candidates = validation.drop(columns=["actual", "current", "majority"])
    winner = candidates.gt(.5).eq(validation.actual, axis=0).mean().idxmax()
    print("Validation", len(validation), "selected", winner)
    print("model accuracy balanced precision recall F1 (%)")
    report(validation)
    train, test = folds[-1]
    print("Final", len(test), test.index.min(), test.target_date.max())
    results = predict(train, test)
    report(results)
    for reference in ("forest", "current"):
        if winner != reference:
            print(winner, "minus", reference, "95% weekly interval (pp)",
                  weekly_interval(results, test.index, winner, reference).round(2))
    if "--forecast" in sys.argv:
        if set(latest.symbol) != set(STOCKS) or latest.target_date.notna().any():
            raise ValueError("Refresh all stocks to the same last session")
        scores = predict(panel, latest)[winner]
        print("Experimental direction after", latest.index.max().date())
        for symbol, score in zip(latest.symbol, scores):
            print(symbol, "up" if score > .5 else "flat_or_down")


if __name__ == "__main__":
    run(Path(next((a for a in sys.argv[1:] if a != "--forecast"), ".venv-benchmark/history")))
