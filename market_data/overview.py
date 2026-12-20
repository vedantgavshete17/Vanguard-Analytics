"""Single-flight synthetic daily snapshot. No route to private research files."""

import os
from datetime import datetime, time
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

from market_data import STOCKS, NAMES, get_history
from ml_engine.indicators import add_indicators
from ml_engine.scoring import calculate_score

IST = ZoneInfo("Asia/Kolkata")


def session(now):
    local = now.astimezone(IST)
    regular = local.weekday() < 5 and time(9, 15) <= local.time() < time(15, 30)
    return "Within regular hours" if regular else "Outside regular hours"


def snapshot(symbol):
    history = get_history(symbol)
    recent = history.iloc[-1]
    previous = float(history.close.iloc[-2]) if len(history) > 1 else None
    price = float(recent.close)
    quote = dict(
        symbol=symbol,
        name=NAMES[symbol],
        as_of=recent.date.date().isoformat(),
        close=price,
        previous=previous,
        change=price - previous if previous else None,
        pct=100 * (price / previous - 1) if previous else None,
        volume=int(recent.volume),
    )
    if len(history) >= 50:
        df = add_indicators(history)
        last = df.iloc[-1]
        try:
            score = calculate_score(df)
        except ValueError:
            return quote
        fields = [
            "sma_20",
            "sma_50",
            "ema_12",
            "ema_26",
            "rsi",
            "macd",
            "macd_signal",
            "macd_histogram",
            "volatility",
            "volume_ratio",
        ]
        quote.update(
            score,
            **{k: float(last[k]) for k in fields},
            momentum=float(df.close.pct_change(5).iloc[-1]),
            drawdown=float((1 - df.close / df.close.cummax()).max()),
        )
    return quote


class Overview:
    def __init__(self):
        self.lock = Lock()
        self.rows = {}
        self.next_check = 0
        self.manual_after = 0
        self.failures = 0
        self.missing = []
        self.last_success = None
        try:
            self.interval = max(
                60, min(86400, int(os.getenv("VANGUARD_REFRESH_SECONDS", "300")))
            )
        except ValueError:
            self.interval = 300

    def read(self, manual=False):
        with self.lock:
            now = monotonic()
            if now >= self.next_check or manual and now >= self.manual_after:
                fresh = {}
                missing = []
                for symbol in STOCKS:
                    try:
                        fresh[symbol] = snapshot(symbol)
                    except (OSError, ValueError, IndexError, OverflowError):
                        missing.append(symbol)
                self.missing = missing
                self.failures = min(6, self.failures + 1) if missing else 0
                delay = (
                    min(900, 15 * 2 ** (self.failures - 1))
                    if missing
                    else self.interval
                )
                self.next_check = now + delay
                self.manual_after = now + (delay if missing else 15)
                if fresh:
                    self.rows = fresh
                    self.last_success = datetime.now(IST).isoformat(timespec="seconds")
            return dict(
                mode="synthetic",
                checked_ist=self.last_success,
                rows=self.rows,
                missing=self.missing,
                retained=bool(self.rows and len(self.missing) == len(STOCKS)),
                refresh_seconds=self.interval,
                session=session(datetime.now(IST)),
            )
