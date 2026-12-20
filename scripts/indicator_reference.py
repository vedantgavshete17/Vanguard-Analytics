"""Independent scalar indicator checks for the test suite."""

from statistics import mean, stdev
import numpy as np


def ema(series, n, alpha=None):
    value = series[0]
    out = []
    for i, x in enumerate(series):
        value += (alpha or 2 / (n + 1)) * (x - value)
        if i >= n - 1:
            out.append(value)
    return out


def references(df):
    c = df.close.tolist()
    v = df.volume.tolist()
    changes = np.diff(c)
    gains, losses = [ema(np.maximum(changes * s, 0), 14, 1 / 14)[-1] for s in (1, -1)]
    fast, slow = ema(c, 12), ema(c, 26)
    macd = np.subtract(fast[-len(slow) :], slow)
    signal = ema(macd, 9)[-1]
    return dict(
        sma_20=mean(c[-20:]),
        sma_50=mean(c[-50:]),
        ema_12=fast[-1],
        ema_26=slow[-1],
        rsi=100 * gains / (gains + losses) if gains + losses else 50,
        macd=macd[-1],
        macd_signal=signal,
        macd_histogram=macd[-1] - signal,
        volume_ratio=v[-1] / mean(v[-21:-1]),
        volatility=stdev([b / a - 1 for a, b in zip(c[-21:-1], c[-20:])]),
        daily_return=c[-1] / c[-2] - 1,
    )
