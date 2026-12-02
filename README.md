[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/PandiChang/btc-scalp-1m-20261201/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/PandiChang/btc-scalp-1m-20261201/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

# Laddered trend rider — BTC 1-minute scalp race

An entry for the make.fun competition **btc-race-4h-20261201-1000**
("BTC scalp race on 1-minute bars: race a trading bot live for 4 hours"):
https://make.fun/bounty/btc-race-4h-20261201-1000

## The idea

The race window is only 240 minutes and ranks bots that make at least
20 trades, so the bot has to trade often without churning itself to
death: a full-size round trip on this pool pays roughly 26 bps in fee,
slippage and price impact, while a typical 1-minute move is only about
7.5 bps. The answer is to ride the trend in small pieces:

- **Entry on a moving-average cross.** When the close crosses up over
  its 28-bar simple moving average, the bot starts a leg. No dip
  trigger, no volatility scaling — the cross is the whole entry signal.
- **Chunked build.** It buys $100 at a time, one chunk per bar, until
  the position is worth $1,000 (10 chunks). Small fills keep price
  impact near 1–3 bps per fill, and the chunking itself supplies the
  trade count the guardrail asks for.
- **Two exits, whichever comes first.** A trailing stop — the close
  falls 55 bps below the highest close since the leg started — or a
  hard time stop of 60 bars since the leg started. The time stop is
  what keeps the bot trading in a steady trend: without it a single
  leg could span the whole race window and leave the bot under
  20 trades.
- **Chunked exit.** It sells $100 at a time, one chunk per bar; the
  last chunk sells the whole remaining quantity so no dust is left
  behind and the next leg can start clean.

All arithmetic is integer basis points on raw price units: no floats,
no clock, no randomness, no network, no files outside the repository,
so two runs on the same data produce byte-identical action logs.

## How it differs from the author's 24h entry

The 24h entry ("sigma-scaled dip rider") enters on a 36-bar dip
trigger with a sigma-scaled threshold, sizes by volatility, confirms
with two bars, and exits on a trailing stop plus an equity-drawdown
circuit breaker. This bot shares none of that: it enters on a
28-bar moving-average cross, sizes in fixed $100 chunks, confirms
with nothing, and exits on a close-based trailing stop plus a 60-bar
time stop. Different trigger, different sizing, different exits.

## Local dev grade

Run from the competition kit (docker unavailable, so `--driver process`):

```sh
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . \
  --worktree --driver process --json
```

Dev window (1,440 1-minute bars, 2026-11-30 10:00 → 2026-12-01 10:00 UTC):

| metric | value |
| --- | --- |
| net PnL | +$13.21 |
| trades | 334 |
| max drawdown | 1.42% |
| fees | $13.37 |

(Tune first with the offline replica in `sim/`; the numbers above are
the `grade-local` result for the submitted `main.py`.)

## Self-check

- [x] One reply per batch, echoing its `seq`
- [x] At most one order per reply, never more than 16
- [x] Buys are at least $100 (the minimum notional); sells empty the
      position on the last chunk
- [x] `max_slippage_bps` set on every order (300)
- [x] No floats, no wall clock, no randomness, no network, no reads
      outside the repository
- [x] Two runs on the same data produce identical action logs
      (verified by `grade-local`)
- [x] Flat bars, missing bars and the final bar handled (missing bar:
      no decision; final bar: orders rejected, position flattened
      by the harness)
- [x] Standard library only; the protocol shim is the kit's own
      `sdk/makefun_bars.py`, copied unchanged into `vendor/`

## Layout

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — the kit's protocol shim, copied unchanged
- `.makefun/owner.json` — claim file naming the entrant's wallet
- `LICENSE` — MIT
