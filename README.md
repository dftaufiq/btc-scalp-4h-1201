# BTC Scalp Race Bot — btc-race-4h-20261201-1000

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/dftaufiq/btc-scalp-4h-1201/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/dftaufiq/btc-scalp-4h-1201/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A trading bot for make.fun's **BTC scalp race on 1-minute bars** (`btc-race-4h-20261201-1000`).
It trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars with $1,000 of
paper money, one bar of fill latency, long only, no leverage.

## Strategy

- **DCA entry:** 7 tranches of $100, every 2 bars from bar 5 ($700 invested, $300
  cash kept as a re-add reserve). Unconditional: the race guardrail needs at least
  20 trades per 240 bars, so the bot must be in the market in every regime.
- **Grid:** while holding, trim $110 when price rises `step` above the last trade
  price (never below 30% of equity invested), re-add $150 when it falls `step`
  below it. `step` adapts to realised volatility: `clamp(1.5 * mean|1m return|`
  over 30 bars, 6, 50) bps. A pace governor widens the step x1.8 once 12+ grid
  trades fired in the last 120 bars, so quiet windows stay busy and busy windows
  stop bleeding fees.
- **Staged take-profit:** sell half at +350 bps over average cost, the rest at
  +450 bps; then the DCA restarts. **Hard stop:** −500 bps from average cost
  (catastrophe only — a tighter stop whipsawed badly in backtests).
- Every order caps slippage at 200 bps. Deterministic: no network, no wall clock,
  no randomness, no files outside the repo.

## Local grade (dev window, 1,440 bars)

Official kit `grade-local` (process driver), verified twice with identical action logs:

| Metric | Value |
|---|---|
| Net PnL | **+$17.26** (gate: > $0; #50 threshold was $18.50) |
| Return | 1.73% |
| Max drawdown | 3.29% (guardrail: ≤ 25%) |
| Trades | 78 (guardrail: ≥ 20 per 240-bar window — met in every 4h block: 23–44) |
| Sharpe (per bar) | 0.017 |
| Fees | $4.26 |

Split-half validation (anti-overfit): first 12h −$10.59, second 12h +$29.29 — the
strategy is simple and drift-driven, not fitted to one half of the window.

## Run

```sh
python3 -P -s main.py   # speaks agent-fun/bars-replay/v1 on stdin/stdout
```

`vendor/makefun_bars.py` is a byte-identical copy of the kit's Python SDK shim.

## License

MIT.
