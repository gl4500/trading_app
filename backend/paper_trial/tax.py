"""Pure FIFO tax model with wash sales and total liability.

Everything is recomputed from scratch from the trade list; no I/O, imports
only the stdlib and ``paper_trial.params``.

Definitions (all rates from the ``Case``; every gain is short-term):

* Share counts are ``int`` or ``Decimal`` (> 0; float is rejected), so a
  fractional reverse-split residual can be sold. Lots hold Decimal shares.
* Lots are FIFO. ``Trade.price_incl_cost`` is the per-share price after cost
  (buys: price x (1 + cost); sells: price x (1 - cost)). Trades dated after
  ``as_of`` are ignored.
* ``realized_net`` = sum of gains/losses of all sales (kind "real" and
  "final") after wash adjustments, netted across tickers.
* Wash sale (kind "real" sales only; "final" sales and the hypothetical
  liquidation are never tested): a loss piece (one FIFO lot slice) is
  disallowed share-for-share, FIFO, against same-ticker replacement shares
  bought within 30 days before or after the sale date (inclusive). A
  before-the-sale replacement must still be held after the sale. Shares left
  over from the same purchase as the sold shares are never their own
  replacement. Each share
  can be a replacement once. The disallowed loss per share is added to the
  replacement share's basis only (it is never otherwise recognised), so a
  replacement sold later carries it into that sale's gain/loss. Holding
  period tacking is not modelled.
* ``div_tax`` = sum over dividends of ``amount`` (total cash) times the
  share-weighted blend of the qualified and non-qualified rate. A paid-on
  share (the first ``Div.shares`` shares in FIFO order held before the ex
  date's sessions) is qualified iff it was held at least 61 days (more than
  60; acquisition day excluded, disposal day included) inside the 121-day
  window [ex - 60, ex + 60], counting only days up to ``as_of``. A share
  still held with fewer than 61 days so far is non-qualified (conservative:
  it can only switch once the days are reached); days already reached are
  final, since days only accumulate. Holding periods ignore wash tacking.
* ``R`` = max(0, st_rate x realized_net) + div_tax. It is always the gross
  reserve and ignores ``tax_paid`` entirely.
* ``L`` = max(0, max(0, st_rate x (realized_net + hypo)) + div_tax
  - tax_paid), where hypo = sum over open lots of
  shares x (marks_net[symbol] - basis_per_share). Losses offset gains across
  tickers; no benefit below zero: the capital part floors at zero before the
  dividend tax is added, so a net loss never offsets dividend tax (ruling R37).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from paper_trial.params import Case

_ZERO = Decimal(0)
_WASH_DAYS = 30
_QUAL_DAYS = 61
_DIV_WINDOW = 60


@dataclass(frozen=True)
class Trade:
    session: date
    symbol: str
    side: str  # "buy" | "sell"
    shares: int | Decimal
    price_incl_cost: Decimal
    kind: str = "real"  # "real" | "final"


@dataclass(frozen=True)
class Div:
    ex: date
    symbol: str
    amount: Decimal  # total cash dividend
    shares: int | Decimal  # entitlement (shares held at the prior close)


@dataclass(frozen=True)
class Lot:
    symbol: str
    shares: Decimal
    basis_per_share: Decimal
    acquired: date


@dataclass(frozen=True)
class TaxResult:
    realized_net: Decimal
    div_tax: Decimal
    R: Decimal
    L: Decimal
    lots: tuple[Lot, ...]


@dataclass
class _OpenLot:
    shares: Decimal
    basis: Decimal
    acquired: date
    purchase: int  # index of the originating buy trade
    washed: bool = False


@dataclass
class _HeldLot:
    acquired: date
    shares: Decimal
    claim: Decimal = _ZERO  # shares the dividend is paid on


def _qty(x: object, what: object) -> Decimal:
    """Positive int/Decimal share count as Decimal; float/bool/<=0 -> ValueError."""
    if isinstance(x, bool) or not isinstance(x, (int, Decimal)):
        raise ValueError(f"shares must be int or Decimal: {what}")
    q = Decimal(x)
    if not q.is_finite() or q <= 0:
        raise ValueError(f"non-positive shares: {what}")
    return q


def _validate(t: Trade) -> None:
    if t.side not in ("buy", "sell") or t.kind not in ("real", "final"):
        raise ValueError(f"bad trade side/kind: {t}")
    _qty(t.shares, t)


def _validate_div(d: Div) -> None:
    _qty(d.shares, d)
    if not isinstance(d.amount, Decimal) or not d.amount.is_finite() or d.amount < 0:
        raise ValueError(f"bad dividend amount: {d}")


def _known_trades(trades: list[Trade], as_of: date) -> list[Trade]:
    for t in trades:
        _validate(t)
    kept = [t for t in trades if t.session <= as_of]
    return sorted(kept, key=lambda t: t.session)  # stable: list order within a day


def _consume(
    lots: list[_OpenLot], t: Trade
) -> list[tuple[Decimal, Decimal, int]]:
    """FIFO-consume ``t.shares``; return (shares, basis, purchase index) slices."""
    need = Decimal(t.shares)
    pieces: list[tuple[Decimal, Decimal, int]] = []
    while need:
        if not lots:
            raise ValueError(f"sell exceeds holdings: {t}")
        lot = lots[0]
        n = min(need, lot.shares)
        pieces.append((n, lot.basis, lot.purchase))
        lot.shares -= n
        need -= n
        if lot.shares == 0:
            lots.pop(0)
    return pieces


def _claim_replacements(
    ts: list[Trade],
    i: int,
    lots: list[_OpenLot],
    pending: dict[int, list[tuple[Decimal, Decimal]]],
    claimed: dict[int, Decimal],
    shares: Decimal,
    loss_ps: Decimal,
    purchase: int,
) -> Decimal:
    """Match ``shares`` loss shares to replacements; return the count matched."""
    sale = ts[i]
    lo = sale.session - timedelta(days=_WASH_DAYS)
    hi = sale.session + timedelta(days=_WASH_DAYS)
    need = shares
    rebuilt: list[_OpenLot] = []
    for lot in lots:  # replacements bought before, still held
        eligible = not lot.washed and lot.purchase != purchase
        if need and eligible and lot.acquired >= lo:
            n = min(need, lot.shares)
            rebuilt.append(
                _OpenLot(n, lot.basis + loss_ps, lot.acquired, lot.purchase, True)
            )
            if lot.shares > n:
                rebuilt.append(
                    _OpenLot(lot.shares - n, lot.basis, lot.acquired, lot.purchase)
                )
            need -= n
        else:
            rebuilt.append(lot)
    lots[:] = rebuilt
    for j in range(i + 1, len(ts)):  # replacements bought after
        if not need or ts[j].session > hi:
            break
        b = ts[j]
        if b.side != "buy" or b.symbol != sale.symbol:
            continue
        n = min(need, Decimal(b.shares) - claimed.get(j, _ZERO))
        if n > 0:
            claimed[j] = claimed.get(j, _ZERO) + n
            pending.setdefault(j, []).append((n, loss_ps))
            need -= n
    return shares - need


def _replay(ts: list[Trade]) -> tuple[Decimal, dict[str, list[_OpenLot]]]:
    open_lots: dict[str, list[_OpenLot]] = {}
    pending: dict[int, list[tuple[Decimal, Decimal]]] = {}
    claimed: dict[int, Decimal] = {}
    realized = _ZERO
    for i, t in enumerate(ts):
        lots = open_lots.setdefault(t.symbol, [])
        if t.side == "buy":
            rest = Decimal(t.shares)
            for n, add in pending.get(i, []):
                lots.append(
                    _OpenLot(n, t.price_incl_cost + add, t.session, i, True)
                )
                rest -= n
            if rest:
                lots.append(_OpenLot(rest, t.price_incl_cost, t.session, i))
            continue
        for n, basis, purchase in _consume(lots, t):
            gain_ps = t.price_incl_cost - basis
            realized += n * gain_ps
            if gain_ps < 0 and t.kind == "real":
                matched = _claim_replacements(
                    ts, i, lots, pending, claimed, n, -gain_ps, purchase
                )
                realized += matched * -gain_ps  # disallowed part is not recognised
    return realized, open_lots


def _held_pieces(d: Div, ts: list[Trade]) -> list[tuple[Decimal, date, date | None]]:
    """(shares, acquired, disposed|None) of the shares the dividend is paid on."""
    lots: list[_HeldLot] = []
    pieces: list[tuple[Decimal, date, date | None]] = []
    snapped = False

    def snap() -> None:
        need = Decimal(d.shares)
        for lot in lots:
            lot.claim = min(lot.shares, need)
            need -= lot.claim
        if need:
            raise ValueError(f"dividend shares exceed holdings: {d}")

    for t in (x for x in ts if x.symbol == d.symbol):
        if not snapped and t.session >= d.ex:
            snap()
            snapped = True
        if t.side == "buy":
            lots.append(_HeldLot(t.session, Decimal(t.shares)))
            continue
        need = Decimal(t.shares)
        while need:
            if not lots:
                raise ValueError(f"sell exceeds holdings: {t}")
            lot = lots[0]
            n = min(need, lot.shares)
            used = min(n, lot.claim)
            if used:
                pieces.append((used, lot.acquired, t.session))
                lot.claim -= used
            lot.shares -= n
            need -= n
            if lot.shares == 0:
                lots.pop(0)
    if not snapped:
        snap()
    pieces.extend((lot.claim, lot.acquired, None) for lot in lots if lot.claim)
    return pieces


def _days_in_window(acq: date, disposed: date | None, ex: date, as_of: date) -> int:
    start = max(acq + timedelta(days=1), ex - timedelta(days=_DIV_WINDOW))
    end = min(ex + timedelta(days=_DIV_WINDOW), as_of)
    if disposed is not None:
        end = min(end, disposed)
    return max(0, (end - start).days + 1)


def _dividend_tax(d: Div, ts: list[Trade], case: Case, as_of: date) -> Decimal:
    qualified = sum(
        n
        for n, acq, disp in _held_pieces(d, ts)
        if _days_in_window(acq, disp, d.ex, as_of) >= _QUAL_DAYS
    )
    total = Decimal(d.shares)
    blended = qualified * case.qual_rate + (total - qualified) * case.nonqual_rate
    return d.amount * blended / total


def compute_tax(
    trades: list[Trade],
    divs: list[Div],
    case: Case,
    marks_net: dict[str, Decimal],
    as_of: date,
    tax_paid: Decimal,
) -> TaxResult:
    """Recompute realized result, dividend tax, reserve R and liability L."""
    ts = _known_trades(trades, as_of)
    for d in divs:
        _validate_div(d)
    realized, open_lots = _replay(ts)
    div_tax = sum(
        (_dividend_tax(d, ts, case, as_of) for d in divs if d.ex <= as_of), _ZERO
    )
    hypo = _ZERO
    merged: dict[tuple[str, date, Decimal], Decimal] = {}
    for sym, lots in open_lots.items():
        for lot in lots:
            if sym not in marks_net:
                raise ValueError(f"no liquidation mark for open symbol {sym}")
            hypo += lot.shares * (marks_net[sym] - lot.basis)
            key = (sym, lot.acquired, lot.basis)
            merged[key] = merged.get(key, _ZERO) + lot.shares
    # Ruling R37 (design v3 3.3): a net short-term loss gives no tax benefit, so the capital part
    # floors at zero before the dividend tax is added; a loss never offsets dividend tax.
    reserve = max(_ZERO, case.st_rate * realized) + div_tax
    total = max(_ZERO, case.st_rate * (realized + hypo)) + div_tax
    out = tuple(Lot(s, n, b, a) for (s, a, b), n in sorted(merged.items()))
    return TaxResult(realized, div_tax, reserve, max(_ZERO, total - tax_paid), out)
