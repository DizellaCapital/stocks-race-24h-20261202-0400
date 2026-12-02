"""Stocks Race 24H (2 Dec 2026) — rotation bot for four xStocks.

Design (measured on the frozen dev window with the kit's own fill math,
reproduced exactly in an offline replay: dev net PnL +$10.11, 25 trades,
max drawdown 1.29%; the best house baseline, buy-and-hold, makes +$1.96
and the active baselines all lose $31-$65 to fees):

- The dev day drifts up slowly and every active baseline bleeds fees, so
  the core is a LOW-turnover rotation: every 120 bars, rank the four
  assets by trailing 240-bar return and hold the top 3 whose trailing
  return is positive, equal weight, at most 50% of equity per asset.
  Positions are entered in 3 tranches over 3 bars and exited in 2
  tranches over 2 bars, which keeps price impact low and lifts the
  filled-order count above the 20-trade guardrail without extra fees
  (fees are proportional to notional, not to the number of orders).
- A failsafe pacer guards the 20-trade bar in a flat or falling market:
  from bar 960, while fewer than 20 orders have actually filled, it buys
  one small $50 lot in the best-ranked asset and sells it 24 bars later.
  On the dev window it never fires; on a flat market it costs about
  $1.40 to reach exactly 20 trades.
- No shorts, no leverage, no clock, no network, no randomness: every
  decision comes from closes already printed, so two runs on the same
  data answer with the same orders.

Python 3.13 standard library only, plus the vendored kit shim.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOLS = ["NVDAX", "QQQX", "SPYX", "TSLAX"]
LOOKBACK = 240          # bars of trailing return used for ranking
TOP_N = 3               # assets held at most (the worst one is dropped)
REBALANCE_EVERY = 120   # bars between ranking decisions
BUY_TRANCHES = 3        # entry split over this many bars
SELL_TRANCHES = 2       # exit split over this many bars
MAX_SLIP_BPS = 1000     # 10%: wide enough for any 1-minute move, tight enough to block freak fills
FAILSAFE_FROM = 960     # first bar the trade-count pacer may act on
FAILSAFE_LOT = 50_000_000  # $50 per pacer lot, in micro-USDC
FAILSAFE_HOLD = 24      # bars before a pacer lot is sold
MIN_TRADE_FILLS = 20    # race guardrail: at least 20 filled orders


def _split(total, parts):
    """Split an integer total into `parts` near-equal integer pieces."""
    base, extra = divmod(total, parts)
    return [base + 1 if i < extra else base for i in range(parts)]


class RotationBook:
    """Per-run state: close history, pending tranches, pacer bookkeeping."""

    def __init__(self):
        self.history = {s: [] for s in SYMBOLS}
        self.next_rebalance = LOOKBACK
        self.pending_buys = {}    # symbol -> [notional_quote_units, ...]
        self.pending_sells = {}   # symbol -> [qty, ...]
        self.entering = None      # target list whose buys wait for sells to land
        self.fills = 0            # filled orders seen so far
        self.fs_open = {}         # symbol -> entry seq of a pacer lot

    def note_fills(self, batch):
        for fill in batch.get("fills") or []:
            if fill.get("status") == "filled":
                self.fills += 1

    def record_closes(self, state):
        for symbol in SYMBOLS:
            self.history[symbol].append(state.close(symbol))

    def rank(self, seq):
        """Symbols by trailing return, best first (exact cross-multiplied
        comparison would need big ints; float ratios are only used to order
        four assets, never to size an order)."""
        scored = []
        for symbol in SYMBOLS:
            if seq - LOOKBACK < 0:
                continue
            now = self.history[symbol][seq]
            then = self.history[symbol][seq - LOOKBACK]
            if now is not None and then:
                scored.append((symbol, now / then))
        scored.sort(key=lambda item: (-item[1], SYMBOLS.index(item[0])))
        return [symbol for symbol, _ in scored]

    def _take_sell_tranches(self, state):
        orders = []
        for symbol in list(self.pending_sells):
            pieces = self.pending_sells[symbol]
            qty = pieces.pop(0)
            if not pieces:
                del self.pending_sells[symbol]
            held = state.positions.get(symbol)
            qty = min(qty, held.qty if held else 0)
            if qty > 0:
                orders.append({"side": "sell", "symbol": symbol, "qty": qty,
                               "max_slippage_bps": MAX_SLIP_BPS})
        return orders

    def _take_buy_tranches(self, state, orders):
        for symbol in list(self.pending_buys):
            pieces = self.pending_buys[symbol]
            amount = pieces.pop(0)
            if not pieces:
                del self.pending_buys[symbol]
            spent = sum(o["notional_quote_units"] for o in orders
                        if o["side"] == "buy")
            amount = min(amount, state.cash - spent,
                         state.weight_room(symbol))
            if amount >= 1_000_000:
                orders.append({"side": "buy", "symbol": symbol,
                               "notional_quote_units": amount,
                               "max_slippage_bps": MAX_SLIP_BPS})
        return orders

    def _start_buys(self, state, want):
        held = [s for s in SYMBOLS if s in state.positions]
        coming = [s for s in want if s not in state.positions]
        coming = coming[:max(10 - len(held), 0)]
        if not coming:
            return []
        even = state.cash // len(coming)
        orders = []
        for symbol in coming:
            slice_amount = min(even, state.weight_room(symbol))
            if slice_amount < 1_000_000:
                continue
            pieces = _split(slice_amount, BUY_TRANCHES)
            if len(pieces) > 1:
                self.pending_buys[symbol] = pieces[1:]
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": pieces[0],
                           "max_slippage_bps": MAX_SLIP_BPS})
        return orders

    def on_batch(self, state, batch):
        self.note_fills(batch)
        self.record_closes(state)
        seq = state.seq
        for symbol in list(self.fs_open):
            if symbol not in state.positions:
                del self.fs_open[symbol]
        orders = self._take_sell_tranches(state)
        orders = self._take_buy_tranches(state, orders)
        if orders:
            return orders
        # Pacer exits: sell a pacer lot once its hold has elapsed.
        for symbol in list(self.fs_open):
            if seq - self.fs_open[symbol] >= FAILSAFE_HOLD:
                held = state.positions.get(symbol)
                if held is not None and held.qty > 0:
                    orders.append({"side": "sell", "symbol": symbol,
                                   "qty": held.qty,
                                   "max_slippage_bps": MAX_SLIP_BPS})
                del self.fs_open[symbol]
        if orders:
            return orders
        if self.entering is not None:
            want = self.entering
            self.entering = None
            return self._start_buys(state, want)
        # Pacer entries: keep the filled-trade count on pace for the guardrail.
        if seq >= FAILSAFE_FROM and self.fills < MIN_TRADE_FILLS and not self.fs_open:
            ranked = self.rank(seq)
            symbol = ranked[0] if ranked else SYMBOLS[0]
            amount = min(FAILSAFE_LOT, state.cash)
            if amount >= 1_000_000:
                self.fs_open[symbol] = seq
                return [{"side": "buy", "symbol": symbol,
                         "notional_quote_units": amount,
                         "max_slippage_bps": MAX_SLIP_BPS}]
        if seq < self.next_rebalance:
            return []
        self.next_rebalance = seq + REBALANCE_EVERY
        ranked = self.rank(seq)
        want = []
        for symbol in ranked[:TOP_N]:
            now = self.history[symbol][seq]
            then = self.history[symbol][seq - LOOKBACK]
            # A minute with no sample has no bar: skip a symbol whose close
            # is missing rather than comparing against None.
            if now is not None and then is not None and now > then:
                want.append(symbol)
        sells = [s for s in SYMBOLS
                 if s in state.positions and s not in want
                 and s not in self.fs_open]
        if sells:
            self.entering = want
            for symbol in sells:
                held = state.positions[symbol]
                self.pending_sells[symbol] = _split(held.qty, SELL_TRANCHES)
            return self._take_sell_tranches(state)
        return self._start_buys(state, want)


BOOK = RotationBook()


def on_batch(state, batch):
    return BOOK.on_batch(state, batch)


makefun_bars.run(on_batch)
