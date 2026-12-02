# Stocks Race 24H — rotation bot for four xStocks

[![make.fun](https://make.fun/badge/stocks-race-24h-20261202-0400)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![make.fun dev](https://make.fun/badge/stocks-race-24h-20261202-0400/dev)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![make.fun race](https://make.fun/badge/stocks-race-24h-20261202-0400/race)](https://make.fun/bounty/stocks-race-24h-20261202-0400)

Entry for [Race a tokenized stock trading bot live for 24 hours](https://make.fun/bounty/stocks-race-24h-20261202-0400) — a bot that trades NVDAX, QQQX, SPYX and TSLAX on 1-minute on-chain prices with $1,000 of paper money.

## Design

Low-turnover rotation: every 120 bars the four assets are ranked by trailing
240-bar return and the top 3 with a positive trailing return are held, equal
weight, at most 50% of equity per asset. Entries are split into 3 tranches
over 3 bars and exits into 2 tranches over 2 bars. A failsafe pacer keeps the
filled-trade count on pace for the 20-trade guardrail in a flat or falling
market (from bar 960 it buys one small $50 lot in the best-ranked asset and
sells it 24 bars later while fewer than 20 orders have filled).

Measured on the frozen dev window with the kit's own fill math, reproduced
exactly in an offline replay: dev net PnL **+$10.11**, 25 trades, max
drawdown 1.29%. The best house baseline (buy-and-hold) makes +$1.96 and the
active baselines all lose $31–$65 to fees.

## Files

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — byte-identical copy of the kit's Python shim
