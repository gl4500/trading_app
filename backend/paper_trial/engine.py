"""Session engine: previous payload + stored snapshots -> next session payload (all 12 books).

Imports only the stdlib and paper_trial.*. Money is Decimal; whole shares (Book enforces).

Init payload (written once by ``init`` via ``save_init`` to ``<root>/init.json``; build it with
``make_init``):
  {"format": 1, "trial_id": str, "t0": "YYYY-MM-DD", "T": "YYYY-MM-DD" (calendar.trial_end(t0)),
   "universe": [sorted A/B symbols, SPY excluded], "session": None,
   "books": {"<arm>:<case>": {"state": Book.to_dict() (after the t0 withdrawal),
                              "orders": [order, ...]}}}
  Arm C books carry one order at init: buy SPY with all entry cash at t0's open.
Session payload (``process_session``; ``SessionStore.commit`` adds "prev_sha256"):
  the init keys with "session": "YYYY-MM-DD", plus
  "snapshots": {"YYYY-MM-DD": sha256 of the stored snapshot file bytes} for every snapshot the
               session could read (z-score window through the latest units_as_of, stale marks),
  "incidents": [{"session", "symbol", "kind", "books": [book keys]}, ...],
  "notes": [{"session", "symbol", "kind": "data_gap", "cause"}, ...], and per book
  {"state", "orders" (queued for the next open), "events", "valuation" (Book.Valuation fields at
   this close), "final" (T only, else None: B_T, tax_paid, cash_after, receivables, reconciled,
   final = cash_after + receivables + WITHDRAWAL), "frozen" ({symbol: {"since", "last_close",
   "ratio"}} positions frozen by an unresolved split, R23)}.
Order: {"kind": "liquidate" | "exit" | "entry", "symbol", "shares": int | None (None = all entry
  cash, Arm C), "z": repr(float) | None}. Entries fill in z order (ascending), ties by symbol.
Event: {"stage": "corporate" | "open" | "intraday" | "close", "kind", ...}; fills carry symbol,
  shares (filled), price (raw, before cost) and reason ("entry", "liquidate", "signal",
  "stop_hard", "stop_trail", "final"); buys also carry "requested".
Incident kinds: missing_bar (no stored bar for d), units_gap (a session between d and a used
  snapshot's units_as_of lacks the symbol's bar: R15 conversion unsafe), split_check_failed (split
  not applied), history_gap (bar present but the 25-session z window has a hole: no signal),
  units_mismatch (overlap refetch disagrees with a stored close, R12/R14), overlap_missing (a
  symbol stored at the overlap session is absent from the refetch), order_unfilled, stale_mark
  (held symbol without a usable bar), frozen (R23, each session a position is frozen),
  final_unfilled. The symbol is not
  traded (and gets no signal) that session (fail-closed) but processing continues (R14).
  Ruling R18: a symbol-level data incident (missing_bar, units_gap, split_check_failed,
  history_gap, units_mismatch) lists, and so invalidates, only the books that hold the symbol or
  have a pending order in it entering the session. If no book does, it is recorded instead in
  "notes" as {"session", "symbol", "kind": "data_gap", "cause": <kind>} (non-invalidating); the
  symbol stays ineligible for entries in every A/B book alike until its 25-session window is
  gap-free again (history_gap).
Entry sizing (R16): total value = cash + marked holdings; dividend receivables are excluded.

Causal order per book and session (constraints "Causal order"), in ``_run_book``:
  (1) ``_corporate``: dividend cash due, splits (Book.split + pending orders' shares x ratio,
      floor), dividend ex-dates (entitlement = shares held at the prior close, cash due 30
      sessions later); (2) ``_open_stage``: queued liquidations, open-gap stops, queued signal
      exits, then entries (z ascending, ties by symbol) against the entry cash left; (3)
      ``_intraday_stage``: stop touches at the level; (4) ``_close``: hw/peak updates, Book.close
      (valuation + stop rule, once), then next-open orders (stopped -> liquidate all; A -> signal
      exits + entries; B -> entries; C -> buy SPY with received dividend cash; none at T-1) or, on T,
      ``_close_stage``: MOC sale of everything (kind "final"), pay exactly L, queue nothing.
Prices for session d come only from feed.bar_for_session / feed.normalized_closes (R15).

Vendor lag (R22): run_until raises DataUnavailable, storing and committing nothing, when a due
session has no bars at all; a per-symbol gap in a published session is a genuine gap (R18).
Crash safety (R20): a crash at any point after a fetch's snapshots are all stored replays to
byte-identical session files. A crash BETWEEN two snapshot writes of one fetch recovers
deterministically from what was stored, but not byte-identically to an uninterrupted run: the
rerun fetches the rest again with a later retrieval time and another overlap session.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from paper_trial import calendar as cal
from paper_trial import exits, feed, signals
from paper_trial.book import Book, Position
from paper_trial.params import ARMS, CASES, DIV_CASH_LAG, HARD, MR_BUY_Z, MR_MIN_ROWS, WITHDRAWAL
from paper_trial.paths import check_root, safe_path
from paper_trial.store import Lock, SessionStore, canonical_bytes, read, write_atomic

FORMAT = 1
SPY = "SPY"
INIT_REL = "init.json"
BOOK_KEYS: tuple[str, ...] = tuple(f"{a}:{c}" for a in ARMS for c in CASES)
_ZERO = Decimal(0)
_N = int(MR_MIN_ROWS)
_LAG = int(DIV_CASH_LAG)
_A, _B, _C = ARMS


# ---------------------------------------------------------------- init payload

def make_init(trial_id: str, t0: date, universe: list[str]) -> dict:
    """The init payload: 12 books after the t0 withdrawal; C queues SPY with all entry cash."""
    syms = sorted(set(universe))
    if SPY in syms or not syms:
        raise ValueError("universe must be non-empty and exclude SPY")
    if not cal.is_session(t0):
        raise ValueError(f"t0 is not a session: {t0}")
    books = {}
    for key in BOOK_KEYS:
        arm, case = key.split(":")
        b = Book(arm, case)
        b.withdraw()
        orders = [_order("entry", SPY, None, None)] if arm == _C else []
        books[key] = {"state": b.to_dict(), "orders": orders}
    return {"format": FORMAT, "trial_id": trial_id, "t0": t0.isoformat(),
            "T": cal.trial_end(t0).isoformat(), "universe": syms, "session": None, "books": books}


def save_init(root: Path, payload: dict) -> Path:
    path = safe_path(Path(root), INIT_REL)
    if path.exists():
        raise FileExistsError(f"init payload already stored: {path}")
    write_atomic(path, payload)
    return path


def load_init(root: Path) -> dict:
    return read(safe_path(Path(root), INIT_REL))


def _order(kind: str, symbol: str, shares: int | None, z: float | None) -> dict:
    return {"kind": kind, "symbol": symbol, "shares": shares, "z": None if z is None else repr(z)}


# ---------------------------------------------------------------- calendar helpers

def _sessions_after(d: date, n: int) -> list[date]:
    return cal.sessions_between(d + timedelta(days=1), d + timedelta(days=2 * n + 15))[:n]


def _next_session(d: date) -> date:
    return _sessions_after(d, 1)[0]


# ---------------------------------------------------------------- market data for session d

@dataclass(frozen=True)
class _Mkt:
    bar: exits.Bar | None  # None: not tradeable this session
    split: Decimal         # 1 when none or not applied
    dividend: Decimal
    z: float | None
    stale: Decimal | None  # last stored close (marking) when bar is None
    pending: Decimal = Decimal(1)  # recorded split ratio whose cross-check failed (R23)


def _has(snaps: dict, d: date, sym: str) -> bool:
    return d in snaps and sym in snaps[d]["bars"]


def _last_close(snaps: dict, sym: str, d: date, used: set) -> Decimal | None:
    seen = [x for x in sorted(snaps) if x < d and _has(snaps, x, sym)]
    if not seen:
        return None
    used.add(seen[-1])
    return feed.normalized_closes(snaps, sym, seen[-1], 1)[0]


def _window(d: date) -> list[date]:
    return cal.previous_sessions(d, _N - 1) + [d]


def _units_hi(snaps: dict, d: date) -> date:
    return max([d] + [date.fromisoformat(snaps[x]["units_as_of"]) for x in _window(d) if x in snaps])


def _market(snaps: dict, sym: str, d: date, used: set) -> tuple[_Mkt, list[str]]:
    kinds: list[str] = []
    raw = feed.bar_for_session(snaps, sym, d)
    later = cal.sessions_between(d + timedelta(days=1), _units_hi(snaps, d))
    if raw is not None and any(not _has(snaps, x, sym) for x in later):
        kinds.append("units_gap")
        raw = None
    elif raw is None:
        kinds.append("missing_bar")
    pending = Decimal(1)
    if raw is not None and raw["split"] != 1:
        prev = [x for x in sorted(snaps) if x < d and _has(snaps, x, sym)]
        used.update(prev[-1:])
        ok = bool(prev) and feed.split_crosscheck(
            feed.bar_for_session(snaps, sym, prev[-1])["close"], prev[-1], d, raw["split"], raw["open"])
        if not ok:
            kinds.append("split_check_failed")
            pending, raw = raw["split"], None
    z = None
    if raw is not None:
        if all(_has(snaps, x, sym) for x in _window(d)):
            zz = signals.zscore(feed.normalized_closes(snaps, sym, d, _N))
            z = None if zz is None else zz[0]
        else:
            kinds.append("history_gap")
    if raw is None:
        return _Mkt(None, Decimal(1), _ZERO, None, _last_close(snaps, sym, d, used), pending), kinds
    b = exits.Bar(d, raw["open"], raw["high"], raw["low"], raw["close"])
    return _Mkt(b, raw["split"], raw["dividend"], z, None), kinds


def _exposed(state: dict, sym: str) -> list[str]:
    """Books holding sym or with a pending order in it entering the session (R18)."""
    out = []
    for key in BOOK_KEYS:
        e = state["books"][key]
        if any(p["symbol"] == sym for p in e["state"]["positions"]) or \
                any(o["symbol"] == sym for o in e["orders"]):
            out.append(key)
    return out


def _data_issue(state: dict, session: str, sym: str, kind: str, incidents: list, notes: list) -> None:
    books = _exposed(state, sym)
    if books:
        incidents.append({"session": session, "symbol": sym, "kind": kind, "books": books})
    else:
        notes.append({"session": session, "symbol": sym, "kind": "data_gap", "cause": kind})


def _incident(d: date, sym: str, kind: str, books: list[str]) -> dict:
    return {"session": d.isoformat(), "symbol": sym, "kind": kind, "books": books}


def _consumed(snaps: dict, d: date, used: set) -> dict:
    lo, hi = _window(d)[0], _units_hi(snaps, d)
    keep = {x for x in snaps if lo <= x <= hi} | used
    return {x.isoformat(): hashlib.sha256(canonical_bytes(snaps[x])).hexdigest() for x in sorted(keep)}


# ---------------------------------------------------------------- per-book stages

class _Ctx:
    """One book's mutable working state for one session."""

    def __init__(self, key: str, entry: dict, d: date, market: dict, incidents: list) -> None:
        self.key, self.d, self.market, self.incidents = key, d, market, incidents
        self.book = Book.from_dict(entry["state"])
        self.orders = [dict(o) for o in entry["orders"]]
        self.events: list[dict] = []
        self.received = _ZERO
        self.frozen = {s: dict(f) for s, f in entry.get("frozen", {}).items()}

    def incident(self, sym: str, kind: str) -> None:
        self.incidents.append(_incident(self.d, sym, kind, [self.key]))

    def sell(self, sym: str, price: Decimal, stage: str, reason: str, kind: str = "real") -> None:
        n = self.book.positions[sym].shares
        self.book.fill(self.d, sym, "sell", n, price, kind)
        self.events.append({"stage": stage, "kind": "sell", "symbol": sym, "shares": n,
                            "price": price, "reason": reason})


def _level(arm: str, pos: Position) -> tuple[Decimal, str] | None:
    if arm == _B:
        return exits.p13_level(pos), "stop_" + exits.p13_reason(pos)
    if arm == _A:
        lvl = exits.arm_a_level(pos)
        return lvl, "stop_hard" if lvl == pos.ref * (1 - HARD) else "stop_trail"
    return None


def _rescale_orders(cx: _Ctx, sym: str, ratio: Decimal) -> None:
    for o in cx.orders:
        if o["symbol"] == sym and o["shares"] is not None:
            o["shares"] = int(Decimal(o["shares"]) * ratio)


def _freeze_step(cx: _Ctx) -> None:
    """R23: a held symbol whose bar is unusable (missing_bar, units_gap, split_check_failed) is
    frozen for this book at its last good close, with any recorded-but-unverified split ratio. It
    stays frozen (no stops, no trades, marked at that close, incident each session) until a usable
    bar's open agrees within 25% with last close / (pending ratio x today's ratio); then the pending
    split is applied at that open. A split never seen keeps it frozen rather than mixing units."""
    for sym in sorted(cx.book.positions):
        m, f = cx.market[sym], cx.frozen.get(sym)
        if f is None:
            if m.bar is None:
                cx.frozen[sym] = {"since": cx.d.isoformat(), "last_close": m.stale, "ratio": m.pending}
            continue
        if m.bar is None or not feed.split_crosscheck(
                f["last_close"], date.fromisoformat(f["since"]), cx.d, f["ratio"] * m.split, m.bar.open):
            continue
        if f["ratio"] != 1:
            cx.book.split(cx.d, sym, f["ratio"], m.bar.open)
            _rescale_orders(cx, sym, f["ratio"])
            cx.events.append({"stage": "corporate", "kind": "split", "symbol": sym, "ratio": f["ratio"]})
        del cx.frozen[sym]
    for sym in sorted(cx.frozen):
        cx.incident(sym, "frozen")


def _corporate(cx: _Ctx) -> None:
    _freeze_step(cx)
    got = cx.book.dividend_cash(cx.d)
    if got:
        cx.received = got
        cx.events.append({"stage": "corporate", "kind": "dividend_cash", "amount": got})
    for sym, m in cx.market.items():
        if m.split == 1:
            continue
        cx.book.split(cx.d, sym, m.split, m.bar.open)
        _rescale_orders(cx, sym, m.split)
        cx.events.append({"stage": "corporate", "kind": "split", "symbol": sym, "ratio": m.split})
    for sym, m in cx.market.items():
        if m.dividend > 0 and sym in cx.book.positions:
            due = _sessions_after(cx.d, _LAG)[-1]
            cx.book.dividend_ex(cx.d, sym, m.dividend, due)
            cx.events.append({"stage": "corporate", "kind": "dividend_ex", "symbol": sym,
                              "per_share": m.dividend, "due": due.isoformat()})


def _stop_candidates(cx: _Ctx):
    for sym in sorted(cx.book.positions):
        pos, bar = cx.book.positions[sym], cx.market[sym].bar
        lvl = _level(cx.book.arm, pos)
        if lvl is not None and bar is not None and pos.entry_session < cx.d and sym not in cx.frozen:
            yield sym, bar, lvl


def _open_stage(cx: _Ctx) -> None:
    by_kind = {k: [o for o in cx.orders if o["kind"] == k] for k in ("liquidate", "exit", "entry")}
    for o in by_kind["liquidate"]:
        _queued_sell(cx, o, "liquidate")
    for sym, bar, (lvl, reason) in list(_stop_candidates(cx)):
        if bar.open <= lvl:
            cx.sell(sym, bar.open, "open", reason)
    for o in by_kind["exit"]:
        _queued_sell(cx, o, "signal")
    for o in sorted(by_kind["entry"], key=lambda o: (float(o["z"] or "-inf"), o["symbol"])):
        _entry(cx, o)


def _queued_sell(cx: _Ctx, o: dict, reason: str) -> None:
    sym = o["symbol"]
    if sym not in cx.book.positions:
        return
    bar = cx.market[sym].bar
    if bar is None or sym in cx.frozen:
        cx.incident(sym, "order_unfilled")
        cx.events.append({"stage": "open", "kind": "unfilled", "symbol": sym, "reason": reason})
        return
    cx.sell(sym, bar.open, "open", reason)


def _entry(cx: _Ctx, o: dict) -> None:
    sym, book = o["symbol"], cx.book
    bar = cx.market[sym].bar
    if bar is None or sym in cx.frozen:
        cx.incident(sym, "order_unfilled")
        cx.events.append({"stage": "open", "kind": "unfilled", "symbol": sym, "reason": "entry"})
        return
    want = o["shares"]
    if want is None:
        cash = book.entry_cash(cx.d)
        want = int(cash // (bar.open * (1 + book.cost))) if cash > 0 else 0
    got = book.fill(cx.d, sym, "buy", want, bar.open) if want > 0 else 0
    kind = "buy" if got else "rejected_for_cash"
    cx.events.append({"stage": "open", "kind": kind, "symbol": sym, "shares": got,
                      "requested": want, "price": bar.open, "reason": "entry"})


def _intraday_stage(cx: _Ctx) -> None:
    for sym, bar, (lvl, reason) in list(_stop_candidates(cx)):
        px = exits.stop_fill(lvl, bar)
        if px is not None:
            cx.sell(sym, px, "intraday", reason)


def _closes(cx: _Ctx) -> dict[str, Decimal]:
    out = {}
    for sym, pos in sorted(cx.book.positions.items()):
        m = cx.market[sym]
        if m.bar is None:
            cx.incident(sym, "stale_mark")
        if sym in cx.frozen:
            out[sym] = cx.frozen[sym]["last_close"]
        elif m.bar is None:
            out[sym] = m.stale
        else:
            exits.close_update(pos, cx.d, m.bar.close)
            out[sym] = m.bar.close
    return out


def _next_orders(cx: _Ctx, v, universe: list[str], last_entry_day: bool) -> list[dict]:
    book = cx.book
    if book.stopped:
        return [_order("liquidate", s, p.shares, None) for s, p in sorted(book.positions.items())]
    out = []
    if book.arm == _A:
        for sym, pos in sorted(book.positions.items()):
            m = cx.market[sym]
            if m.bar is not None and m.z is not None and sym not in cx.frozen:
                pnl = float((m.bar.close - pos.ref) / pos.ref)
                if exits.mr_signal_exit(m.z, pnl):
                    out.append(_order("exit", sym, pos.shares, m.z))
    if last_entry_day:
        return out
    if book.arm == _C:  # R24: re-derived while flat and one share is affordable; reinvest receipts
        m = cx.market[SPY]
        px = m.stale if m.bar is None else m.bar.close
        flat = SPY not in book.positions and px is not None and v.entry_cash >= px * (1 + book.cost)
        return out + ([_order("entry", SPY, None, None)] if cx.received > 0 or flat else [])
    total = v.cash + v.holdings  # R16: receivables excluded
    for sym in universe:
        m = cx.market[sym]
        if sym in book.positions or m.bar is None or m.z is None or m.z > float(MR_BUY_Z):
            continue
        n = signals.entry_shares(m.z, m.bar.close, total, v.entry_cash)
        if n > 0:
            out.append(_order("entry", sym, n, m.z))
    return out


def _close_stage(cx: _Ctx, closes: dict, v) -> dict:
    """T only: MOC sale of every position at the close, then pay exactly L; nothing queued."""
    for sym in sorted(cx.book.positions):
        bar = cx.market[sym].bar
        if bar is None or sym in cx.frozen:
            cx.incident(sym, "final_unfilled")
            continue
        cx.sell(sym, bar.close, "close", "final", kind="final")
    tax = cx.book.mark(cx.d, {s: closes[s] for s in cx.book.positions}).L
    cx.book.pay_tax(cx.d, tax)
    rec = sum((a for _, _, a in cx.book.receivables), _ZERO)
    cash = cx.book.cash
    return {"B_T": v.B, "tax_paid": tax, "cash_after": cash, "receivables": rec,
            "reconciled": cash + rec == v.B, "final": cash + rec + WITHDRAWAL}


def _run_book(cx: _Ctx, universe: list[str], is_t: bool, last_entry_day: bool) -> dict:
    _corporate(cx)
    _open_stage(cx)
    _intraday_stage(cx)
    closes = _closes(cx)
    v = cx.book.close(cx.d, closes)
    final, orders = None, []
    if is_t:
        final = _close_stage(cx, closes, v)
    else:
        orders = _next_orders(cx, v, universe, last_entry_day)
    return {"state": cx.book.to_dict(), "orders": orders, "events": cx.events,
            "valuation": asdict(v), "final": final, "frozen": cx.frozen}


# ---------------------------------------------------------------- session

def process_session(state: dict, d: date, snaps: dict) -> dict:
    """Pure: the previous payload (init or session) + all stored snapshots -> session d's payload."""
    t0, T = date.fromisoformat(state["t0"]), date.fromisoformat(state["T"])
    prev = state["session"]
    expected = t0 if prev is None else _next_session(date.fromisoformat(prev))
    if d != expected or d > T:
        raise ValueError(f"session {d} out of order (expected {expected}, T {T})")
    if d not in snaps:
        raise ValueError(f"no stored snapshot for {d}")
    universe = list(state["universe"])
    incidents: list[dict] = []
    notes: list[dict] = []
    check = snaps[d].get("overlap_check")
    for field, kind in (("mismatch", "units_mismatch"), ("missing", "overlap_missing")):
        for sym in (check or {}).get(field, []):
            _data_issue(state, check["session"], sym, kind, incidents, notes)
    used: set = set()
    market = {}
    for sym in universe + [SPY]:
        market[sym], kinds = _market(snaps, sym, d, used)
        for k in kinds:
            _data_issue(state, d.isoformat(), sym, k, incidents, notes)
    last_entry_day = d >= cal.previous_sessions(T, 1)[0]
    books = {}
    for key in BOOK_KEYS:
        cx = _Ctx(key, state["books"][key], d, market, incidents)
        books[key] = _run_book(cx, universe, d == T, last_entry_day)
    return {"format": FORMAT, "trial_id": state["trial_id"], "t0": state["t0"], "T": state["T"],
            "universe": universe, "session": d.isoformat(), "snapshots": _consumed(snaps, d, used),
            "incidents": incidents, "notes": notes, "books": books}


# ---------------------------------------------------------------- runner

class DataUnavailable(RuntimeError):
    """A due session cannot be stored yet: no published bars (R22), a fetch retrieved on the date of
    a later session that has no stored snapshot (R33), or a symbol returning zero rows that had an
    overlap bar (R34). Nothing was
    stored or committed; the run is retried later."""

    def __init__(self, session: date, detail: str | None = None) -> None:
        super().__init__(detail or f"no bars published for session {session.isoformat()}")
        self.session = session


def _overlap_check(old: dict, raw: dict, overlap: date, symbols: list[str]) -> dict:
    """Compare the refetched overlap session with the stored one (feed.check_units, R12)."""
    key = overlap.isoformat()
    refetch = feed.units_as_of(raw["retrieved_utc"])
    stored_units = date.fromisoformat(old["units_as_of"])
    closes, bad, missing = {}, [], []
    for sym in symbols:
        rows = raw["bars"].get(sym, {})
        if sym in old["bars"] and key not in rows:
            missing.append(sym)
        if sym not in old["bars"] or key not in rows:
            continue
        splits = {date.fromisoformat(k): b["split"] for k, b in rows.items() if b["split"] != 1}
        closes[sym] = rows[key]["close"]
        if not feed.check_units(overlap, old["bars"][sym]["close"], stored_units, closes[sym],
                                refetch, splits):
            bad.append(sym)
    return {"session": key, "refetch_units_as_of": refetch.isoformat(), "closes": closes,
            "mismatch": bad, "missing": missing}


def _fetch_missing(root: Path, source, symbols: list[str], todo: list[date]) -> None:
    """Fetch every unstored session of todo in one request that also covers the latest stored
    session before them (overlap); store every snapshot before any is processed. R22: if any
    needed session has no bar at all (vendor not yet published), nothing from the fetch is stored
    and DataUnavailable is raised (retried on the next run). The same holds (R33) when the fetch was
    retrieved on a date that leaves a later session without a stored snapshot (its prices are in
    units that may include that session's split, which is not yet known: e.g. a catch-up at 09:00 ET
    the next session morning; rerun after 18:00 ET), and (R34) when a symbol returns zero rows for
    the whole request although it has a bar in the stored overlap session (a hidden vendor error)."""
    stored = feed.stored_sessions(root)
    need = [x for x in todo if x not in stored]
    if not need:
        return
    before = [x for x in stored if x < need[0]]
    overlap = before[-1] if before else None
    raw = source.fetch(symbols, overlap or need[0], need[-1])
    units = feed.units_as_of(raw["retrieved_utc"])
    later = [x for x in cal.sessions_between(need[-1] + timedelta(days=1), units) if x not in stored]
    if later:
        raise DataUnavailable(need[-1], (
            f"fetch for session {need[-1].isoformat()} was retrieved on {units.isoformat()}, the date of "
            f"later session {later[0].isoformat()}, which has no stored snapshot (its split units are not "
            "yet known); nothing stored: rerun after 18:00 ET"))
    check = None
    if overlap is not None:
        old = feed.load_snapshot(root, overlap)
        empty = sorted(s for s in symbols if s in old["bars"] and not raw["bars"].get(s))
        if empty:
            raise DataUnavailable(need[0], (
                f"vendor returned zero rows for {', '.join(empty)} (each has a bar in stored session "
                f"{overlap.isoformat()}); retryable feed failure, nothing stored: rerun later"))
        check = _overlap_check(old, raw, overlap, symbols)
    snaps = [feed.snapshot_for_session(raw, x) for x in need]
    for x, snap in zip(need, snaps):
        if not snap["bars"]:
            raise DataUnavailable(x)
    if check is not None:
        snaps[0]["overlap_check"] = check
    for snap in snaps:
        feed.save_snapshot(root, snap)


def run_until(root: Path, feed_source, today: date) -> list[date]:
    """Process, in order, every session from t0 through min(today, T) not yet stored; return them.
    Holds the run lock, removes orphan temp files first, fetches missing snapshots, then commits
    one session file per session. Rerunning after a crash recomputes byte-identical files.
    Raises DataUnavailable (before processing anything) when a due session is unpublished."""
    root = check_root(root)
    with Lock(root):
        return run_locked(root, feed_source, today)


def run_locked(root: Path, feed_source, today: date) -> list[date]:
    """run_until's body for a caller that already holds the run lock (the CLI holds it across its
    integrity checks and the run, so no other runner can interleave)."""
    root = check_root(root)
    sessions = SessionStore(root)
    sessions.remove_orphans()
    init = load_init(root)
    t0, T = date.fromisoformat(init["t0"]), date.fromisoformat(init["T"])
    done = sessions.processed()
    if done != cal.sessions_between(t0, T)[:len(done)]:
        raise RuntimeError("stored sessions are not a gap-free prefix of the trial")
    todo = cal.sessions_between(t0, min(today, T))[len(done):]
    if not todo:
        return []
    _fetch_missing(root, feed_source, list(init["universe"]) + [SPY], todo)
    snaps = {x: feed.load_snapshot(root, x) for x in feed.stored_sessions(root)}
    state = sessions.load(done[-1]) if done else init
    out = []
    for x in todo:
        if x not in snaps:
            break
        sessions.commit(x, process_session(state, x, snaps))
        state = sessions.load(x)
        out.append(x)
    return out
