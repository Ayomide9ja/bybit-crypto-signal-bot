# Ayomide's Bybit Crypto Signal Bot

Hi, I'm **Ayomide Olaniran Timothy** ([@Ayomide9ja](https://github.com/Ayomide9ja)), an AWS Cloud / DevOps engineer based in Lagos, Nigeria.

I built this project to research a simple question: can a disciplined bot scan Bybit spot pairs and find **1–4 day buy setups** with a clear entry, stop loss and take profit — without chasing hype or pretending every market move is an opportunity?

This is my paper-first research bot for **1–4 day, long-only spot swing signals** on liquid USDT pairs. My rule is simple: evidence first, real money only if the numbers earn it.

It scans the market on closed 4H candles and, only when every gate passes, produces a signal card with:

- entry zone and maximum chase price
- stop loss
- TP1 at +1R and TP2 at +2R
- 4-day time stop / expiry
- score and the reasons the coin qualified
- funding-rate context and crowded-long warning
- position-size example based on account size and risk percentage

If nothing qualifies, it says **no trade**. That is a feature, not a failure.

## Honest status

**This version has not proven a live edge and must be paper-traded first.**

The best candidate tested so far (v1 rules plus score ≥ 50) produced, after assumed fees/slippage:

- 240 trades, Jan 2023–Nov 2026
- 43.33% win rate
- profit factor 1.045
- expectancy +0.0296R per trade
- validation period 2025–2026: profit factor 0.971, expectancy −0.0076R

That is roughly break-even after costs and **fails the project's live-trading gate**. Do not use it with real money expecting consistent profit. See `docs/BACKTEST_RESULTS.md`.

## v2 research update (19 Dec 2026)

I challenged whether v1 was the best possible construction and ran a
predeclared v2 pass: seven spot variants (breadth, cross-sectional
ranking, limit-pullback entry, trailing exit, regime-adaptive bounce,
concentration cap, funding+breadth) and five futures long/short variants
(symmetric trend, Donchian breakout/breakdown, regime-adaptive,
small-target 1H intraday), plus a literal 5–40 chart-points test.

Headlines:

- **No variant passes the live gate.** The scheduled paper scanner stays
  v1.1 spot, unchanged, until I decide otherwise.
- Best candidate: **F1 symmetric futures long/short** — 252 trades,
  PF 1.128, +0.067R overall; validation 2025–2026 PF 1.273, +0.128R.
  Shorts are genuinely additive (80 trades, PF 1.106). Still paper-only:
  development was weak and 2026 carries the result.
- Literal 5–40 point targets on BTC cannot clear taker fees (40 points
  ≈ 0.067% vs ~0.17% round-trip cost). Minimum sensible target is
  ~0.5% of price; signals must be framed in points, %, ATR and R
  together. Small-target 1H intraday variants lost heavily
  (PF 0.40–0.56 over 2,000+ trades).

Full audit, tables and decision: `docs/V2_RESEARCH.md`. Hypotheses were
declared before testing in `research/V2_HYPOTHESES.md` and
`research/FUTURES_HYPOTHESES.md`.

## Safety boundary

- Public market data only.
- No API key is read.
- No order can be placed by this code.
- Spot, long-only, no leverage.
- Default risk example: 0.5% of account per trade, maximum 4 concurrent positions, maximum 25% of account notional in one coin.
- I review every signal myself and place any real trade manually.

## Data source

The scanner tries **Bybit public spot data first**. If Bybit's public API is unreachable from the machine running the bot, it falls back to OKX public spot data for established USDT pairs and labels the report `okx-fallback`.

Always verify on Bybit before acting:

1. the pair exists on Bybit spot;
2. the live price is still inside the entry zone;
3. the spread is acceptable;
4. my account can trade that pair.

## Run a scan

```bash
python3 src/bybit_signal_bot.py scan \
  --source auto \
  --account 1000 \
  --risk-pct 0.5 \
  --output signals/latest.json \
  --paper-file signals/paper_journal.json
```

Useful options:

```bash
--source bybit        # Bybit only; fail rather than fall back
--source okx          # OKX public data only
--top 40              # maximum universe size
--min-turnover 3000000
--min-score 50
--account 5000        # sizing example only; not connected to an account
--risk-pct 0.5
```

## Run the backtest

```bash
python3 src/bybit_signal_bot.py backtest \
  --start 2023-01 \
  --end 2026-11 \
  --cost-bps 15 \
  --min-score 50 \
  --output docs/backtest_results.json
```

Historical candles come from Binance Vision spot archives as a price-history proxy because Bybit's public API was country-blocked from the build machine. The live scanner still tries Bybit first.

## Research variants

```bash
python3 research/variant_research.py
```

This compares the predeclared strategy families on 2023–2024 development data. Results are in `research/variant_development_results.json`.

v2 research pass (spot variants, futures long/short, literal points):

```bash
python3 research/v2_research.py        # spot v2 variants + v1 audit
python3 research/futures_research.py   # futures long/short variants
python3 research/points_research.py    # literal 5-40 chart points
```

Hypotheses were declared before testing (`research/V2_HYPOTHESES.md`,
`research/FUTURES_HYPOTHESES.md`); results in `research/v2_results.json`,
`research/futures_results.json`, `research/points_results.json`, written
up in `docs/V2_RESEARCH.md`. No variant passed the live gate.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Project layout

```text
src/bybit_signal_bot.py       scanner, indicators, paper journal, backtester
tests/test_strategy.py        unit tests
docs/STRATEGY.md              exact rules and reasoning
docs/BACKTEST_RESULTS.md      results, variants and gate decision
docs/TEST_PLAN.md             paper forward-test protocol
docs/backtest_results.json    full candidate backtest output
research/variant_research.py  strategy-family comparison
research/v2_research.py       spot v2 variants + quantified v1 audit
research/futures_research.py  futures long/short variants
research/points_research.py   literal 5-40 chart-points test
docs/V2_RESEARCH.md           v2 audit, results and decision
examples/sample_signal.md     what a signal card looks like
```

## Disclaimer

This is research software, not financial advice. Crypto is volatile; a stop loss does not guarantee the exit price, especially during gaps, outages or illiquidity. Never trade money you cannot afford to lose.
