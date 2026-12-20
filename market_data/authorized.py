"""Offline validation for user-authorized NSE end-of-day exports. No web routes."""

from datetime import datetime
from pathlib import Path
import os
import numpy as np
import pandas as pd

from market_data import STOCKS, PRICE_COLUMNS, clean_history
from market_data.overview import IST


def validate_export(path: Path, symbol: str, sessions, *, adjusted=False):
    if os.getenv("PORT") or os.getenv("RENDER") or symbol not in STOCKS:
        raise PermissionError("Local research only")
    if path.is_symlink() or path.stat().st_size > 5_000_000:
        raise ValueError("Unsupported export")
    raw = pd.read_csv(path)
    if raw.empty or not raw.symbol.eq(symbol + ".NS").all():
        raise ValueError("Export symbol mismatch")
    rows = clean_history(raw)
    if len(rows) != len(raw) or not rows.date.equals(
        pd.to_datetime(sessions).reset_index(drop=True)
    ):
        raise ValueError("Invalid OHLCV, missing or duplicate sessions")
    if rows.date.max().date() >= datetime.now(IST).date():
        raise ValueError("Only completed prior sessions are accepted")
    if adjusted:
        adj = pd.to_numeric(
            raw.set_index("date").adjusted_close.reindex(
                rows.date.dt.strftime("%Y-%m-%d")
            ),
            errors="coerce",
        ).to_numpy()
        if not np.isfinite(adj).all() or (adj <= 0).any():
            raise ValueError("Invalid adjustment")
        factor = adj / rows.close.to_numpy()
        rows[PRICE_COLUMNS] = rows[PRICE_COLUMNS].mul(factor, axis=0)
    return rows
