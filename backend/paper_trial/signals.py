"""Mean-reversion z-score (matches MeanReversionAgent._calculate_zscore) and entry sizing.

Constants come from params.py; no config read.
"""
from __future__ import annotations

import math
from decimal import Decimal

import pandas as pd

from paper_trial.params import ENTRY_CASH_CAP, MR_MIN_ROWS, MR_PERIOD, MR_POS, MR_Z_FULL

_PERIOD = int(MR_PERIOD)
_MIN_ROWS = int(MR_MIN_ROWS)


def zscore(closes: list[Decimal]) -> tuple[float, float] | None:
    """(z, z_trend) of the last close vs a 20-close rolling mean/sample std; None if < 25 closes
    or the latest std is zero/NaN. z_trend = last minus first of the up-to-5 latest z values."""
    if len(closes) < _MIN_ROWS:
        return None
    close = pd.Series([float(c) for c in closes])
    mean = close.rolling(window=_PERIOD).mean()
    std = close.rolling(window=_PERIOD).std()
    latest_std = float(std.iloc[-1])
    if latest_std == 0 or math.isnan(latest_std):
        return None
    z = (float(close.iloc[-1]) - float(mean.iloc[-1])) / latest_std
    recent: list[float] = []
    for i in range(-5, 0):
        if float(std.iloc[i]) == 0:
            continue
        zi = (float(close.iloc[i]) - float(mean.iloc[i])) / float(std.iloc[i])
        if not math.isnan(zi):
            recent.append(zi)
    trend = recent[-1] - recent[0] if len(recent) >= 2 else 0.0
    return float(z), trend


def entry_shares(z: float, close: Decimal, total_value: Decimal, entry_cash: Decimal) -> int:
    """floor(min(total x 0.15 x min(1, |z|/3), 0.95 x entry cash) / close); 0 if no cash."""
    if entry_cash <= 0 or close <= 0:
        return 0
    scale = min(Decimal(1), abs(Decimal(repr(float(z)))) / MR_Z_FULL)
    target = min(total_value * MR_POS * scale, ENTRY_CASH_CAP * entry_cash)
    return max(0, int(target // close))
