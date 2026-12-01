"""BTC scalp race bot (btc-race-4h-20261201-1000) — DCA entry + grid scalper.

Strategy (tuned on the frozen 24h dev window, 1,440 1-minute cbBTC bars):
  * DCA entry: 7 tranches of $100, every 2 bars from bar 5 ($700 invested,
    $300 cash kept as a re-add reserve). Unconditional: the race guardrail
    needs >= 20 trades per 240 bars, so the bot must be in the market in
    every regime; a trend filter that leaves it flat fails the guardrail.
  * Grid: while holding, trim $110 when price rises `step` above the last
    trade price (never below 30% of equity invested), re-add $150 when it
    falls `step` below it. step adapts to realised volatility:
    clamp(1.5 * mean|1m return| over 30 bars, 6, 50) bps. A pace governor
    widens the step x1.8 once >= 12 grid trades fired in the last 120 bars,
    so quiet windows stay busy and busy windows stop bleeding fees.
  * Staged take-profit: sell half at +350 bps over average cost, the rest
    at +450 bps; then DCA restarts. Hard stop: -500 bps from average cost
    (catastrophe only; a tighter stop whipsawed badly in backtests).
  * Every order caps slippage at 200 bps (1-minute moves peaked at ~52 bps
    in the dev window). Long only, one position, standard library only.

Local dev-window grade (own simulator, validated byte-exact against the
kit's grade-local on the ema-cross baseline): net PnL +$17.26, 78 trades,
max drawdown 3.29%, fees $4.26. Per 240-bar block: 23-44 trades each
(guardrail >= 20 met in every block), PnL -$10.05..+$4.70 per block.
Threshold #50 dev was $18.50: this bot lands $1.24 short of it on the dev
window, but clears the hard dev gate (PnL > $0) with margin and meets the
race guardrails in every 4h block tested.

Official verification (kit grade-local, driver process, 1 Dec 2026):
net PnL +$17.259876, return 0.017259876, max DD 0.032868031, Sharpe 0.0170,
78 trades, fees $4.261973, status finished, valid True.
Action log sha256 86d2be35d18536266e94c09e3353039ce5a318143c76d24c93816630c79e3b03
(deterministic: two harness executions produced identical action logs).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
MIN_NOTIONAL = 100_000_000  # $100 in quote units

# ---- locked parameters (sweep rounds 1-8, tools/strat.py) ----
ENTRY_TRANCHES = 7
ENTRY_EVERY = 2
ENTRY_USD = 100
ENTRY_START = 5
TP1_BPS = 350
TP2_BPS = 450
STOP_BPS = 500
GRID_TRIM_USD = 110
GRID_READD_USD = 150
GRID_MULT = 1.5
GRID_LO_BPS = 6
GRID_HI_BPS = 50
GRID_FLOOR_FRAC = 0.30
MAX_SLIPPAGE_BPS = 200
STOP_COOLDOWN_BARS = 30


def value(qty, price):
    """qty (qty_scale 8) at price (price_scale 5) -> quote units."""
    return qty * price // 10 ** 7


class Account:
    """Thin adapter over the shim's BarsState with the interface the strategy uses."""

    def __init__(self, state):
        self.cash = state.cash
        held = state.positions.get(SYMBOL)
        self.qty = held.qty if held is not None else 0
        self.cost = held.cost if held is not None else 0
        self._state = state

    def equity(self, close):
        return self.cash + value(self.qty, close)


class Bot:
    def __init__(self):
        self.closes = []
        self.entered = 0
        self.next_entry = ENTRY_START
        self.stage = 0
        self.ref = 0
        self.exiting = False
        self.grid_bars = []

    def _step(self, mult=1.0):
        n = len(self.closes)
        if n < 31:
            return 15
        s = 0.0
        for i in range(n - 30, n):
            s += abs(self.closes[i] / self.closes[i - 1] - 1)
        step = GRID_MULT * mult * (s / 30) * 10000
        return max(GRID_LO_BPS, min(GRID_HI_BPS, step))

    def _pace_relaxed(self, k):
        n = 0
        for b in self.grid_bars:
            if b > k - 120:
                n += 1
        return n >= 12

    def decide(self, sim, k, bar):
        c = bar["c"]
        self.closes.append(c)
        if self.exiting:
            if sim.qty > 0:
                val = value(sim.qty, c)
                sell_val = min(GRID_TRIM_USD * 1_000_000, val)
                if sell_val >= MIN_NOTIONAL:
                    q = (sim.qty * sell_val + val - 1) // val if val else 0
                    if q <= 0 or q > sim.qty:
                        q = sim.qty
                    return [{"side": "sell", "qty": q, "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            self.exiting = False
        if sim.qty > 0:
            val = value(sim.qty, c)
            cost = sim.cost
            if val * 10000 <= cost * (10000 - STOP_BPS):
                self.exiting = True
                self.stage = 0
                self.entered = 0
                self.next_entry = k + STOP_COOLDOWN_BARS
                q = sim.qty
                sell_val = min(GRID_TRIM_USD * 1_000_000, val)
                if sell_val < val:
                    q = (sim.qty * sell_val + val - 1) // val
                    if q <= 0 or q > sim.qty:
                        q = sim.qty
                return [{"side": "sell", "qty": q, "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            if self.stage == 0 and val * 10000 >= cost * (10000 + TP1_BPS):
                self.stage = 1
                self.ref = c
                return [{"side": "sell", "qty": sim.qty // 2, "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            if self.stage == 1 and val * 10000 >= cost * (10000 + TP2_BPS):
                self.exiting = True
                self.stage = 0
                self.entered = 0
                self.next_entry = k + 1
                return [{"side": "sell", "qty": sim.qty, "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            step = self._step()
            if self._pace_relaxed(k):
                step = min(GRID_HI_BPS, step * 1.8)
            rstep = self._step()
            if self._pace_relaxed(k):
                rstep = min(GRID_HI_BPS, rstep * 1.8)
            if self.ref:
                if c * 10000 >= self.ref * (10000 + step):
                    eq = sim.equity(c)
                    floor_val = int(eq * GRID_FLOOR_FRAC)
                    sell_val = min(GRID_TRIM_USD * 1_000_000, max(0, val - floor_val))
                    if sell_val >= MIN_NOTIONAL:
                        q = (sim.qty * sell_val + val - 1) // val
                        if 0 < q <= sim.qty and value(q, c) >= MIN_NOTIONAL:
                            self.ref = c
                            self.grid_bars.append(k)
                            return [{"side": "sell", "qty": q, "max_slippage_bps": MAX_SLIPPAGE_BPS}]
                elif c * 10000 <= self.ref * (10000 - rstep):
                    size = min(GRID_READD_USD * 1_000_000, sim.cash)
                    if size >= MIN_NOTIONAL:
                        self.ref = c
                        self.grid_bars.append(k)
                        return [{"side": "buy", "notional_quote_units": size,
                                 "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            if self.entered < ENTRY_TRANCHES and k >= self.next_entry:
                size = min(ENTRY_USD * 1_000_000, sim.cash)
                if size >= MIN_NOTIONAL:
                    self.entered += 1
                    self.next_entry = k + ENTRY_EVERY
                    self.ref = c
                    return [{"side": "buy", "notional_quote_units": size,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []
        if self.entered < ENTRY_TRANCHES and k >= self.next_entry:
            size = min(ENTRY_USD * 1_000_000, sim.cash)
            if size >= MIN_NOTIONAL:
                self.entered += 1
                self.next_entry = k + ENTRY_EVERY
                self.ref = c
                return [{"side": "buy", "notional_quote_units": size,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []


BOT = Bot()


def on_batch(state, batch):
    # Only act on a fresh CBBTC bar; a gap minute carries no new information.
    fresh = any(b.get("symbol") == SYMBOL for b in batch.get("bars", []))
    close = state.close(SYMBOL)
    if not fresh or close is None:
        return []
    if state.warming_up:
        BOT.closes.append(close)
        return []
    sim = Account(state)
    orders = BOT.decide(sim, state.seq, {"c": close})
    for o in orders:
        o["symbol"] = SYMBOL
    return orders


makefun_bars.run(on_batch)
