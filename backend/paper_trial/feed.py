"""Daily data feed and immutable as-observed snapshots.

Observed yfinance conventions (fixtures yf_nvda_split.json / yf_spy_div.json, captured
2026-12-29 with yfinance 1.2.0, `history(auto_adjust=False, actions=True)`):
  * Split: pre-split OHLC returned by the vendor is ALREADY rescaled (NVDA closes before the
    2024-06-10 10:1 split read ~95-122, not ~950-1220); the split row carries `Stock Splits`
    = 10.0. So a bar fetched later for an old date is in the vendor's current units, which is
    why snapshots hold only the bar of the session they were fetched for, as observed then, and
    `normalized_closes` rebuilds a consistent history from stored closes and recorded splits.
  * Dividends: `Dividends` on the ex-date (SPY 1.595 on 2024-03-15); Open/High/Low/Close are the
    real unadjusted prints; only `Adj Close` carries dividend adjustment (we never use it).
Parsing: prices are rounded to 4 dp, split ratio and dividend to 6 dp, from the float repr
(removes float32 noise). A split of 0 (none) is stored as 1. A bar with a NaN OHLC is omitted
(missing data, handled fail-closed by the caller).

Raw form returned by DailyFeed.fetch (start/end are inclusive dates):
  {"request": {"symbols", "start", "end", "auto_adjust", "actions"}, "retrieved_utc",
   "yfinance_version", "bars": {symbol: {"YYYY-MM-DD": {open, high, low, close, split, dividend}}}}
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Callable, Protocol

from paper_trial.paths import safe_path
from paper_trial.store import read, write_atomic

_PRICE_Q = Decimal("0.0001")
_RATIO_Q = Decimal("0.000001")
_FILE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")


class SnapshotExists(RuntimeError):
    """A stored snapshot is never rewritten or refetched."""


class DailyFeed(Protocol):
    def fetch(self, symbols: list[str], start: date, end: date) -> dict: ...


def _dec(text: str, q: Decimal) -> Decimal:
    return Decimal(text).quantize(q)


def parse_rows(rows: list[dict]) -> dict[str, dict]:
    """rows: dicts with 'date' and string values for Open/High/Low/Close/Dividends/Stock Splits."""
    out: dict[str, dict] = {}
    for r in rows:
        px = {k: Decimal(r[k]) for k in ("Open", "High", "Low", "Close")}
        if any(v.is_nan() for v in px.values()):
            continue
        split = _dec(r.get("Stock Splits", "0"), _RATIO_Q)
        div = Decimal(r.get("Dividends", "0"))
        out[r["date"]] = {
            "open": px["Open"].quantize(_PRICE_Q), "high": px["High"].quantize(_PRICE_Q),
            "low": px["Low"].quantize(_PRICE_Q), "close": px["Close"].quantize(_PRICE_Q),
            "split": split if split > 0 else Decimal(1),
            "dividend": Decimal(0) if div.is_nan() else div.quantize(_RATIO_Q),
        }
    return out


def _frame_rows(frame) -> list[dict]:
    rows = []
    for idx, rec in frame.iterrows():
        row = {"date": idx.strftime("%Y-%m-%d")}
        for col in ("Open", "High", "Low", "Close", "Dividends", "Stock Splits"):
            row[col] = repr(float(rec[col])) if col in frame.columns else "0.0"
        rows.append(row)
    return rows


class YFinanceFeed:
    """Network feed; used only at runtime by run_until. yfinance is imported lazily here."""

    def __init__(self, ticker_factory: Callable | None = None) -> None:
        self._factory = ticker_factory

    def fetch(self, symbols: list[str], start: date, end: date) -> dict:
        factory, version = self._factory, "injected"
        if factory is None:
            import yfinance as yf
            factory, version = yf.Ticker, yf.__version__
        retrieved = datetime.now(timezone.utc).isoformat()
        bars = {}
        for sym in symbols:
            frame = factory(sym).history(start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                                         auto_adjust=False, actions=True)
            bars[sym] = parse_rows(_frame_rows(frame)) if len(frame) else {}
        return {"request": {"symbols": list(symbols), "start": start.isoformat(), "end": end.isoformat(),
                            "auto_adjust": False, "actions": True},
                "retrieved_utc": retrieved, "yfinance_version": version, "bars": bars}


def snapshot_for_session(raw: dict, d: date) -> dict:
    """The as-observed snapshot of one session: only d's bar of each symbol that has one, plus
    request params, retrieval UTC time and vendor version. Other dates in raw are dropped."""
    key = d.isoformat()
    bars = {s: dict(b[key]) for s, b in raw["bars"].items() if key in b}
    return {"session": key,
            "meta": {"request": raw["request"], "retrieved_utc": raw["retrieved_utc"],
                     "yfinance_version": raw["yfinance_version"]},
            "bars": bars}


def _snap_path(root: Path, d: date) -> Path:
    return safe_path(root, f"data/{d.isoformat()}.json")


def save_snapshot(root: Path, snap: dict) -> Path:
    """Write data/<session>.json atomically; refuse if one is already stored."""
    path = _snap_path(root, date.fromisoformat(snap["session"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise SnapshotExists(f"snapshot already stored: {snap['session']}")
    write_atomic(path, snap)
    return path


def load_snapshot(root: Path, d: date) -> dict:
    return read(_snap_path(root, d))


def stored_sessions(root: Path) -> list[date]:
    folder = safe_path(root, "data")
    if not folder.is_dir():
        return []
    return sorted(date.fromisoformat(p.stem) for p in folder.iterdir() if _FILE_RE.match(p.name))


def normalized_closes(snapshots: dict[date, dict], symbol: str, upto: date, n: int) -> list[Decimal]:
    """Last n stored closes of symbol up to and including upto, each divided by the product of the
    split ratios recorded after it (up to and including upto). Only stored snapshots are read."""
    seen = [(d, snapshots[d]["bars"][symbol]) for d in sorted(snapshots)
            if d <= upto and symbol in snapshots[d]["bars"]]
    out: list[Decimal] = []
    factor = Decimal(1)
    for _, bar in reversed(seen):
        out.append(bar["close"] / factor)
        factor *= bar["split"]
        if len(out) == n:
            break
    return out[::-1]
