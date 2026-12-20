"""Compare Indian close and next pre-open decisions on identical dates."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from experiments.benchmark import enrich, features, windows
from market_data import STOCKS

ROOT = Path(".venv-benchmark")
ETFS = ("INDA", "SPY", "QQQ", "EPI")


def overnight(panel, prices, decision_dates):
    """US session labels are NY dates. Only completed prior dates are eligible."""
    prices = prices.sort_index().dropna()

    def prior(days):
        pos = prices.index.searchsorted(days, side="left") - 1
        if (pos < 0).any():
            raise ValueError("US history starts too late")
        return prices.iloc[pos].to_numpy()

    if not (np.asarray(decision_dates) > panel.index.to_numpy()).all():
        raise ValueError("Expected the next Indian session date")
    change = prior(decision_dates) / prior(panel.index) - 1
    signals = pd.DataFrame(change, index=panel.index, columns=prices.columns)
    signals["innovation"] = signals.INDA - panel.basket
    return signals


def estimates(train, test, signals, forecast=False, export=False):
    cols = train.columns.difference(["symbol", "target_date", "next_return", *signals])
    y = train.next_return.gt(0).astype(int)
    forest = RandomForestClassifier(n_estimators=160, max_depth=8, min_samples_leaf=90,
                                    random_state=42, n_jobs=2)
    result = pd.DataFrame(index=test.index)
    if not forecast:
        forest.fit(train[cols], y)
        result["close"] = forest.predict_proba(test[cols])[:, 1]
    for name, extra in [("close_linear", []), ("preopen", list(signals))]:
        fields = ["day", "relative", "shock", "relative_week", "gap", "intraday",
                  "rank", "trend", "rsi", "volume", "basket", "breadth"] + extra
        model = make_pipeline(StandardScaler(), LogisticRegression(alpha=100))
        model.fit(train[fields], y)
        result[name] = model.predict_proba(test[fields])[:, 1]
    if export:
        import json
        scaler, classifier = model.steps[0][1], model.steps[1][1]
        weights = classifier.coef_[0] / scaler.scale_
        artifact = dict(fields=fields, weights=weights.tolist(),
                        intercept=float(classifier.intercept_[0] - weights @ scaler.mean_),
                        cutoff=float(cutoff_value(train, signals)),
                        trained_through=str(train.target_date.max().date()))
        path = Path("ml_engine/preopen.json")
        path.write_text(json.dumps(artifact, indent=2) + "\n")
        from ml_engine.scenario import probability
        np.testing.assert_allclose(probability(test, artifact), result.preopen, atol=1e-10)
    if not forecast:
        result["actual"] = test.next_return.gt(0).to_numpy()
    return result


def summarize(frame, name, threshold):
    keep = (frame[name] - .5).abs() >= threshold
    correct = (frame[name] > .5) == frame.actual
    stats = pd.DataFrame({"hits": correct & keep, "n": keep}, index=frame.index)
    weekly = stats.groupby(frame.index.to_period("W")).sum().to_numpy()
    draw = np.random.default_rng(42).integers(len(weekly), size=(3000, len(weekly)))
    totals = weekly[draw].sum(axis=1)
    bounds = np.percentile(100 * totals[:, 0] / totals[:, 1], [2.5, 97.5])
    print(name, "cut", round(threshold, 5), "count", keep.sum(),
          "coverage", round(100*keep.mean(), 2), "accuracy", round(100*correct[keep].mean(), 2),
          "weekly interval", bounds.round(2))


def cutoff_value(panel, fields):
    earlier = list(windows(panel))[:-1]
    calibration = pd.concat([estimates(a, b, fields, True) for a, b in earlier])
    return (calibration.preopen - .5).abs().quantile(.75)


def run(session=None, export=False):
    panel = enrich(pd.concat([features(pd.read_csv(ROOT / "history" / f"{s}.csv")).assign(symbol=s)
                              for s in STOCKS]))
    latest = panel.loc[panel.index == panel.index.max()].copy()
    panel = panel.dropna()
    prices = pd.concat([pd.read_csv(ROOT / f"{s}.csv", index_col="date", parse_dates=True)
                        .Close.rename(s) for s in ETFS], axis=1)
    signals = overnight(panel, prices, panel.target_date)
    fields = list(signals)
    panel[fields] = signals.to_numpy()
    if export:
        estimates(panel, panel.tail(500), fields, forecast=True, export=True)
        return
    if session is not None:
        day = pd.Timestamp(session)
        if set(latest.symbol) != set(STOCKS) or latest.target_date.notna().any():
            raise ValueError("Refresh all stocks to the same last session")
        if not 0 < (day - latest.index.max()).days <= 5:
            raise ValueError("Specify the next Indian session after the cached close")
        last_us = prices.dropna().index[prices.dropna().index < day].max()
        if pd.isna(last_us) or (day - last_us).days > 4:
            raise ValueError("Refresh the ETF cache")
        latest[fields] = overnight(latest, prices, pd.DatetimeIndex([day]*len(latest))).to_numpy()
        cut = cutoff_value(panel, fields)
        predictions = estimates(panel, latest, fields, True).preopen
        print("Indian session", day.date(), "previous Indian close", latest.index.max().date(),
              "US close", last_us.date())
        for symbol, score in zip(latest.symbol, predictions):
            direction = "up" if score > .5 else "flat_or_down"
            print(symbol, direction if abs(score-.5) >= cut else "skip")
        return
    scores = [estimates(a, b, fields) for a, b in windows(panel)]
    validation = pd.concat(scores[:-1])
    for name in ("close", "close_linear", "preopen"):
        print("Validation", name, 100*((validation[name] > .5) == validation.actual).mean())
        for q in (0, .75, .90, .95):
            threshold = (validation[name] - .5).abs().quantile(q) if q else 0
            summarize(scores[-1], name, threshold)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", help="Next Indian trading date YYYY-MM-DD")
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    run(args.session, args.export)
