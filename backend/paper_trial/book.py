"""Per-book state: cash, positions, tax history, dividends, valuation, stop flag.

A pure state object (no I/O, no calendar); imports only the stdlib and
paper_trial.*. Money is Decimal (default 28-digit context); whole shares,
except a reverse-split residual, which is sold at once as cash in lieu.

* ``withdraw()`` once, before any fill: cash -= WITHDRAWAL; units become
  UNITS0 x (START_CASH - WITHDRAWAL) / START_CASH (1,000 -> 900).
* ``fill``: buys pay raw x (1 + cost), sells receive raw x (1 - cost). A buy
  shrinks to floor(entry cash / (raw x (1 + cost))) shares, entry cash =
  cash - R (R from tax.compute_tax as of the session); 0 means rejected for
  cash. ``ref`` = raw fill price, ``hw`` starts at ref, ``peak_pnl`` at 0.
  Arms A/B buy only symbols not held; Arm C may add (ref then becomes the
  share-weighted raw price; no exit reads it).
* ``split(session, symbol, ratio, open_price)`` (ratio = new shares per old):
  the symbol's whole Trade/Div history is rewritten (shares x ratio,
  price / ratio) so tax sees split-adjusted history; a held position gets
  shares x ratio, ref and hw / ratio, peak_pnl unchanged; a fractional
  residual is sold at open_price x (1 - cost), a taxable "real" sale.
* ``dividend_ex``: entitlement = shares held now (the prior close, since
  corporate actions run first); amount is a receivable (in B, not in entry
  cash) until ``dividend_cash`` on or after the caller-supplied due session.
* Valuation (constraints.md "Valuation"): holdings = sum(shares x close);
  C = sum(shares x close x cost); L, R = compute_tax(marks_net = close x
  (1 - cost), tax_paid); B = cash + receivables + holdings - C - L; entry cash
  = cash - R; NAV = B / units; DD_B = 1 - NAV / max NAV (max starts at the
  t0- NAV 100); DD_A = 1 - B / max B (max starts at B_0- = 100,000).
  ``mark(session, closes)`` is pure: drawdowns are measured against
  max(committed high, this value) and ``stopped`` is the committed flag; use
  it for sizing or inspection. ``close(session, closes)`` is the one commit
  per session (strictly increasing sessions, else ValueError): it updates
  max NAV and max B and sets ``stopped`` once DD_B > DD_LIMIT (never cleared).
* ``pay_tax(session, amount)``: cash -= amount, tax_paid += amount (amount a
  finite Decimal >= 0), so L drops by the amount and B is unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from paper_trial.params import (
    ARMS, CASES, DD_LIMIT, START_CASH, UNITS0, WITHDRAWAL,
)
from paper_trial.tax import Div, Trade, compute_tax

_ZERO = Decimal(0)


@dataclass
class Position:
    symbol: str
    shares: int
    ref: Decimal
    hw: Decimal
    peak_pnl: Decimal
    entry_session: date


@dataclass(frozen=True)
class Valuation:
    cash: Decimal
    receivables: Decimal
    holdings: Decimal
    C: Decimal
    L: Decimal
    R: Decimal
    B: Decimal
    entry_cash: Decimal
    units: Decimal
    nav: Decimal
    dd_a: Decimal
    dd_b: Decimal
    stopped: bool


def _price(x: object) -> Decimal:
    if not isinstance(x, Decimal) or not x.is_finite() or x <= 0:
        raise ValueError(f"price must be a positive Decimal: {x!r}")
    return x


class Book:
    def __init__(self, arm: str, case_key: str) -> None:
        if arm not in ARMS or case_key not in CASES:
            raise ValueError(f"unknown arm/case: {arm} {case_key}")
        self.arm = arm
        self.case_key = case_key
        self.cash = START_CASH
        self.units = UNITS0
        self.withdrawn = False
        self.tax_paid = _ZERO
        self.max_nav = START_CASH / UNITS0
        self.max_b = START_CASH
        self.stopped = False
        self.last_close: date | None = None
        self.positions: dict[str, Position] = {}
        self.trades: list[Trade] = []
        self.divs: list[Div] = []
        self.receivables: list[tuple[date, str, Decimal]] = []

    @property
    def cost(self) -> Decimal:
        return CASES[self.case_key].cost

    def withdraw(self) -> None:
        if self.withdrawn or self.trades:
            raise ValueError("withdrawal is once, before any order")
        self.cash -= WITHDRAWAL
        self.units = UNITS0 * (START_CASH - WITHDRAWAL) / START_CASH
        self.withdrawn = True

    def _tax(self, session: date, marks_net: dict[str, Decimal]):
        return compute_tax(
            self.trades, self.divs, CASES[self.case_key], marks_net, session, self.tax_paid
        )

    def entry_cash(self, session: date) -> Decimal:
        """cash - R as of ``session`` (R ignores the marks, so any mark will do)."""
        return self.cash - self._tax(session, {s: _ZERO for s in self.positions}).R

    def fill(self, session: date, symbol: str, side: str, shares: int,
             raw_price: Decimal, kind: str = "real") -> int:
        """Execute at ``raw_price``; return the shares actually filled."""
        if not self.withdrawn:
            raise ValueError("fill before the t0 withdrawal")
        if isinstance(shares, bool) or not isinstance(shares, int) or shares <= 0:
            raise ValueError(f"shares must be a positive int: {shares!r}")
        raw = _price(raw_price)
        if side == "buy":
            return self._buy(session, symbol, shares, raw)
        if side == "sell":
            return self._sell(session, symbol, shares, raw, kind)
        raise ValueError(f"bad side: {side}")

    def _buy(self, session: date, symbol: str, shares: int, raw: Decimal) -> int:
        if self.stopped:
            raise ValueError("book is stopped: no new entries")
        held = self.positions.get(symbol)
        if held is not None and self.arm != "C_spy":
            raise ValueError(f"{self.arm} buys only symbols not held: {symbol}")
        price = raw * (1 + self.cost)
        budget = self.entry_cash(session)
        n = min(shares, int(budget // price)) if budget > 0 else 0
        if n <= 0:
            return 0
        self.cash -= n * price
        self.trades.append(Trade(session, symbol, "buy", n, price, "real"))
        if held is None:
            self.positions[symbol] = Position(symbol, n, raw, raw, _ZERO, session)
        else:
            total = held.shares + n
            held.ref = (held.ref * held.shares + raw * n) / total
            held.hw = max(held.hw, held.ref)
            held.shares = total
        return n

    def _sell(self, session: date, symbol: str, shares: int, raw: Decimal, kind: str) -> int:
        held = self.positions.get(symbol)
        if held is None or shares > held.shares:
            raise ValueError(f"sell exceeds holdings: {symbol} {shares}")
        price = raw * (1 - self.cost)
        self.cash += shares * price
        self.trades.append(Trade(session, symbol, "sell", shares, price, kind))
        held.shares -= shares
        if held.shares == 0:
            del self.positions[symbol]
        return shares

    def split(self, session: date, symbol: str, ratio: Decimal, open_price: Decimal) -> None:
        r = _price(ratio)
        self.trades = [
            Trade(t.session, t.symbol, t.side, Decimal(t.shares) * r,
                  t.price_incl_cost / r, t.kind) if t.symbol == symbol else t
            for t in self.trades
        ]
        self.divs = [
            Div(d.ex, d.symbol, d.amount, Decimal(d.shares) * r) if d.symbol == symbol else d
            for d in self.divs
        ]
        held = self.positions.get(symbol)
        if held is None:
            return
        scaled = Decimal(held.shares) * r
        whole = int(scaled)
        residual = scaled - whole
        held.shares, held.ref, held.hw = whole, held.ref / r, held.hw / r
        if residual:
            price = _price(open_price) * (1 - self.cost)
            self.cash += residual * price
            self.trades.append(Trade(session, symbol, "sell", residual, price, "real"))
        if whole == 0:
            del self.positions[symbol]

    def dividend_ex(self, session: date, symbol: str, per_share: Decimal, cash_due: date) -> None:
        if not isinstance(per_share, Decimal) or not per_share.is_finite() or per_share < 0:
            raise ValueError(f"bad dividend per share: {per_share!r}")
        if cash_due <= session:
            raise ValueError("dividend cash must be due after the ex-date")
        held = self.positions.get(symbol)
        if held is None:
            return
        amount = per_share * held.shares
        self.divs.append(Div(session, symbol, amount, held.shares))
        self.receivables.append((cash_due, symbol, amount))

    def dividend_cash(self, session: date) -> Decimal:
        """Move receivables due on or before ``session`` into cash; return the amount."""
        due = sum((a for d, _, a in self.receivables if d <= session), _ZERO)
        self.receivables = [r for r in self.receivables if r[0] > session]
        self.cash += due
        return due

    def pay_tax(self, session: date, amount: Decimal) -> None:
        """Pay ``amount`` of tax from cash (``session`` names the payment date)."""
        if not isinstance(amount, Decimal) or not amount.is_finite() or amount < 0:
            raise ValueError(f"tax payment must be a finite Decimal >= 0: {amount!r}")
        self.cash -= amount
        self.tax_paid += amount

    def mark(self, session: date, closes: dict[str, Decimal]) -> Valuation:
        """Value the book at ``closes`` without changing any state."""
        return self._value(session, closes, self.stopped)

    def close(self, session: date, closes: dict[str, Decimal]) -> Valuation:
        """Value at the session's closes and commit highs and the stop flag (once)."""
        if self.last_close is not None and session <= self.last_close:
            raise ValueError(f"session {session} already closed (last {self.last_close})")
        v = self._value(session, closes, self.stopped)
        self.max_nav = max(self.max_nav, v.nav)
        self.max_b = max(self.max_b, v.B)
        self.last_close = session
        if v.dd_b > DD_LIMIT:
            self.stopped = True
        return replace(v, stopped=self.stopped)

    def _value(self, session: date, closes: dict[str, Decimal], stopped: bool) -> Valuation:
        missing = [s for s in self.positions if s not in closes]
        if missing:
            raise ValueError(f"no close for held symbols: {missing}")
        held = [(p.shares, _price(closes[s])) for s, p in self.positions.items()]
        holdings = sum((n * c for n, c in held), _ZERO)
        costs = sum((n * c * self.cost for n, c in held), _ZERO)
        marks = {s: closes[s] * (1 - self.cost) for s in self.positions}
        tax = self._tax(session, marks)
        rec = sum((a for _, _, a in self.receivables), _ZERO)
        b = self.cash + rec + holdings - costs - tax.L
        nav = b / self.units
        return Valuation(
            self.cash, rec, holdings, costs, tax.L, tax.R, b, self.cash - tax.R,
            self.units, nav, 1 - b / max(self.max_b, b), 1 - nav / max(self.max_nav, nav),
            stopped,
        )

    def to_dict(self) -> dict:
        return {
            "arm": self.arm, "case_key": self.case_key, "cash": str(self.cash),
            "units": str(self.units), "withdrawn": self.withdrawn,
            "tax_paid": str(self.tax_paid), "max_nav": str(self.max_nav),
            "max_b": str(self.max_b), "stopped": self.stopped,
            "last_close": None if self.last_close is None else self.last_close.isoformat(),
            "positions": [
                {"symbol": p.symbol, "shares": p.shares, "ref": str(p.ref), "hw": str(p.hw),
                 "peak_pnl": str(p.peak_pnl), "entry_session": p.entry_session.isoformat()}
                for p in self.positions.values()
            ],
            "trades": [
                {"session": t.session.isoformat(), "symbol": t.symbol, "side": t.side,
                 "shares": str(t.shares), "price": str(t.price_incl_cost), "kind": t.kind}
                for t in self.trades
            ],
            "divs": [
                {"ex": d.ex.isoformat(), "symbol": d.symbol, "amount": str(d.amount),
                 "shares": str(d.shares)}
                for d in self.divs
            ],
            "receivables": [
                {"due": d.isoformat(), "symbol": s, "amount": str(a)}
                for d, s, a in self.receivables
            ],
        }

    @classmethod
    def from_dict(cls, d: dict) -> Book:
        b = cls(d["arm"], d["case_key"])
        b.cash, b.units = Decimal(d["cash"]), Decimal(d["units"])
        b.withdrawn, b.stopped = bool(d["withdrawn"]), bool(d["stopped"])
        b.tax_paid = Decimal(d["tax_paid"])
        b.max_nav, b.max_b = Decimal(d["max_nav"]), Decimal(d["max_b"])
        day = date.fromisoformat
        b.last_close = None if d["last_close"] is None else day(d["last_close"])
        b.positions = {
            p["symbol"]: Position(p["symbol"], int(p["shares"]), Decimal(p["ref"]),
                                  Decimal(p["hw"]), Decimal(p["peak_pnl"]),
                                  day(p["entry_session"]))
            for p in d["positions"]
        }
        b.trades = [
            Trade(day(t["session"]), t["symbol"], t["side"], Decimal(t["shares"]),
                  Decimal(t["price"]), t["kind"])
            for t in d["trades"]
        ]
        b.divs = [
            Div(day(v["ex"]), v["symbol"], Decimal(v["amount"]), Decimal(v["shares"]))
            for v in d["divs"]
        ]
        b.receivables = [
            (day(r["due"]), r["symbol"], Decimal(r["amount"])) for r in d["receivables"]
        ]
        return b
