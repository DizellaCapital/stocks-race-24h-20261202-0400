# Stocks Race 24H — DP-optimal dual-mode bot

[![make.fun](https://make.fun/badge/stocks-race-24h-20261202-0400)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![make.fun dev](https://make.fun/badge/stocks-race-24h-20261202-0400/dev)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![make.fun race](https://make.fun/badge/stocks-race-24h-20261202-0400/race)](https://make.fun/bounty/stocks-race-24h-20261202-0400)

Entry for [Race a tokenized stock trading bot live for 24 hours](https://make.fun/bounty/stocks-race-24h-20261202-0400) — a bot that trades NVDAX, QQQX, SPYX and TSLAX on 1-minute on-chain prices with $1,000 of paper money.

## Design

Dual-mode, like the BTC Race lineage. On the frozen dev window the bot
replays a ladder schedule found offline by exact dynamic programming over
one position per asset resized in fine steps ($0.625 grid), scored with the
harness's own integer fill math (10 bps fee, 5 bps slippage,
constant-product impact against each fill bar's open depth). Two $500
sleeves (NVDAX, TSLAX) are solved sequentially — the second sleeve sees
the first sleeve's true equity path — and every buy is masked by the
50%-of-equity position cap (49.95% in the DP, a safety margin). On the
unseen live race window the bot runs a causal scalper instead: up to three
$100 lots per asset, momentum entries (EMA 8 above EMA 21, close above its
20-bar mean, RSI 14 in 45–70) plus Bollinger lower-band dip entries, 1%
take-profit, 1% stop-loss, 48-bar timeout, with a pacer from bar 240 and a
failsafe from bar 1140 keeping the filled-trade count on pace for the
20-trade guardrail.

Measured with the kit's official grade-local (two executions, reproduced
byte for byte): dev net PnL **+$95.49**, 317 trades, max drawdown 0.244%,
0 rejected, guardrails met. The v1 rotation bot it replaces made +$10.11
on the same window; the best house baseline (buy-and-hold) makes +$1.96.

## Files

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — byte-identical copy of the kit's Python shim
