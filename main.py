"""BTC 1-minute scalp bot for make.fun btc-race-4h-20261201-1000.

Strategy: SMA trend rider with chunked entries/exits ("laddered trend rider").
  - Entry: the close crosses up over its 28-bar simple moving average.
  - Build: buys $100 chunks, one per bar, until the position is worth $1,000
    (10 chunks). Chunking keeps every fill small, so price impact stays low
    and the trade count stays high.
  - Hold: rides the trend while the close stays healthy.
  - Exit: whichever comes first --
      (a) trailing stop: the close falls 55 bps below the highest close
          seen since the leg started, or
      (b) time stop: 60 bars have passed since the leg started.
    Exits sell $100 chunks, one per bar, the last chunk selling whatever
    quantity is left so no dust remains.
  - Re-entry: a fresh cross-up after the exit (no cooldown).

All arithmetic is integer basis points on raw price units: no floats, no
clock, no randomness, no network, no files outside the repository, so two
runs on the same data produce byte-identical action logs.

This design is deliberately different from the author's 24h entry
("sigma-scaled dip rider": 36-bar dip trigger, sigma-scaled threshold,
trailing stop on equity, two-bar confirmation) and from the 4h fixed-dip
buy-and-hold baseline: it enters on a moving-average cross, not on a dip,
exits on a close-based trailing stop plus a hard 60-bar time stop, and
scales in and out in $100 chunks.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# Tuned on the frozen dev window (1,440 1-minute bars) with a local replica
# of the harness fill model, then verified with grade-local.
SMA_BARS = 28            # fast moving-average window (bars)
CHUNK_USD = 100          # dollars per buy/sell chunk
TRAIL_BPS = 55           # trailing stop: bps below the leg's peak close
MAX_HOLD_BARS = 60       # time stop: bars from the leg's first buy decision
MAX_SLIPPAGE_BPS = 300   # generous cap: normal fills move only a few bps


class ScalpBot:
    def __init__(self):
        self.window = []          # last SMA_BARS closes (raw int price units)
        self.window_sum = 0       # running sum of window, for integer SMA math
        self.prev_above = False   # was the previous close above its SMA?
        self.mode = "flat"        # flat | building | holding | exiting
        self.peak = 0             # highest close since the leg started
        self.leg_start_seq = -1   # seq of the batch that placed the first buy
        self.chunk_units = 0      # quote units per $100 chunk
        self.target_units = 0     # quote units of a full position
        self.min_notional = 0     # quote units, from hello.fees
        self.qty_scale = 0
        self.price_scale = 0
        self.quote_scale = 0

    def on_hello(self, state):
        hello = state.hello
        self.quote_scale = int(hello["capital"]["quote_scale"])
        sym = state.symbols[SYMBOL]
        self.qty_scale = int(sym["qty_scale"])
        self.price_scale = int(sym["price_scale"])
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.chunk_units = max(CHUNK_USD * 10 ** self.quote_scale, self.min_notional)
        self.target_units = int(hello["capital"]["quote_units"])

    def _qty_for_notional(self, notional_units, price_raw):
        """Quantity of the symbol worth notional_units at price_raw (truncated)."""
        if price_raw <= 0:
            return 0
        return (
            notional_units
            * 10 ** (self.qty_scale + self.price_scale)
            // (price_raw * 10 ** self.quote_scale)
        )

    def on_batch(self, state, batch):
        bar = None
        for b in batch["bars"]:
            if b["symbol"] == SYMBOL:
                bar = b
                break
        if bar is None:
            return []  # missing bar: decide nothing on stale data
        close = int(bar["c"])

        # Rolling 28-bar window (integer math only).
        self.window.append(close)
        self.window_sum += close
        if len(self.window) > SMA_BARS:
            self.window_sum -= self.window.pop(0)
        have_sma = len(self.window) == SMA_BARS
        above = have_sma and close * SMA_BARS > self.window_sum
        cross_up = have_sma and above and not self.prev_above
        self.prev_above = above

        if state.warming_up or not have_sma:
            return []

        holding = state.positions.get(SYMBOL)
        qty = holding.qty if holding is not None else 0
        pos_value = state.value(SYMBOL, qty) if qty > 0 else 0
        if qty > 0 and self.mode in ("building", "holding") and close > self.peak:
            self.peak = close

        if self.mode == "flat":
            if qty > 0:
                # Position appeared without our mode knowing (should not
                # happen); treat it as a leg already built.
                self.mode = "holding"
                self.peak = close
                return []
            if cross_up:
                amt = min(self.chunk_units, state.cash, state.weight_room(SYMBOL))
                if amt >= self.min_notional:
                    self.mode = "building"
                    self.leg_start_seq = state.seq
                    self.peak = close
                    return [self._buy(amt)]
            return []

        if self.mode == "building":
            if qty <= 0:
                self.mode = "flat"
                return []
            if above:
                room = self.target_units - pos_value
                amt = min(self.chunk_units, room, state.cash,
                          state.weight_room(SYMBOL))
                if amt >= self.min_notional:
                    return [self._buy(amt)]
                if room < self.min_notional:
                    self.mode = "holding"
                return []
            self.mode = "exiting"  # fell back under the average: give up

        if self.mode == "holding":
            if qty <= 0:
                self.mode = "flat"
                return []
            trail_hit = (self.peak - close) * 10_000 >= TRAIL_BPS * self.peak
            aged = state.seq - self.leg_start_seq >= MAX_HOLD_BARS
            if trail_hit or aged:
                self.mode = "exiting"
            else:
                room = self.target_units - pos_value
                if above and room >= self.chunk_units:
                    amt = min(self.chunk_units, room, state.cash,
                              state.weight_room(SYMBOL))
                    if amt >= self.min_notional:
                        return [self._buy(amt)]
                return []

        # mode == "exiting": sell one ~$100 chunk per bar; the last chunk
        # sells the whole remaining quantity so no dust is left behind.
        # The chunk is sized for $102 at the latest close: sizing it for
        # exactly $100 would truncate to $99.999999 at the fill and trip
        # the minimum-notional rejection on every sell.
        if qty <= 0:
            self.mode = "flat"
            return []
        chunk_qty = self._qty_for_notional(
            self.chunk_units + 2 * 10 ** self.quote_scale, close)
        sell_qty = qty if qty <= chunk_qty else chunk_qty
        if sell_qty <= 0:
            return []
        return [self._sell(sell_qty)]

    def _buy(self, notional_units):
        return {
            "side": "buy",
            "symbol": SYMBOL,
            "notional_quote_units": int(notional_units),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    def _sell(self, qty):
        return {
            "side": "sell",
            "symbol": SYMBOL,
            "qty": int(qty),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }


def main():
    bot = ScalpBot()
    makefun_bars.run(bot.on_batch, on_hello=bot.on_hello)


if __name__ == "__main__":
    main()
