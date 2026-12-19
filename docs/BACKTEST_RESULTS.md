# Backtest results

## Decision first

**FAIL for live money. Paper/research only.**

The best candidate is roughly break-even after costs and was slightly negative in the 2025–2026 validation period. That is not a consistent money-making edge.

## Method

- Period: Jan 2023–Nov 2026, complete months
- Timeframe: 4H spot candles
- Universe: 24 fixed, established USDT pairs
- Historical data: Binance Vision spot archives as a price-history proxy, because Bybit's public API returned a country block from the build machine
- Signal: closed 4H candle
- Entry: next 4H open; skip if above max chase price
- Exit: stop loss, +2R take profit, or 4-day time stop
- Intrabar assumption: if stop and target are both touched in one bar, stop fills first
- Costs: 15 bps adverse on entry and 15 bps adverse on exit
  - assumption: 0.10% fee + 0.05% slippage each side
- Starting equity: 10,000 USDT
- Risk: 0.5% per trade
- Maximum concurrent positions: 4
- Maximum notional per coin: 25% of equity
- Cooldown: 2 days per symbol after exit

Full machine-readable output: `docs/backtest_results.json`.

## Original v1: all signals, no score floor

| Period | Trades | Win rate | Profit factor | Expectancy | Total R |
|---|---:|---:|---:|---:|---:|
| Overall | 432 | 40.51% | 0.914 | −0.0419R | −18.10R |
| Development 2023–2024 | 227 | 44.05% | 1.044 | +0.0267R | +6.06R |
| Validation 2025–2026 | 205 | 36.59% | 0.773 | −0.1178R | −24.16R |
| Zero-cost diagnostic | 432 | 41.44% | 1.019 | +0.0143R | +6.17R |

Interpretation: the raw entry rules had almost no gross edge. Costs turned a near-zero idea negative.

## v1.1 candidate: score ≥ 50

| Period | Trades | Win rate | Profit factor | Expectancy | Total R | Return on 10k | Max realised DD |
|---|---:|---:|---:|---:|---:|---:|---:|
| Overall | 240 | 43.33% | 1.045 | +0.0296R | +7.11R | +2.83% | 10.24% |
| Development 2023–2024 | 131 | 45.04% | 1.107 | +0.0606R | +7.94R | +3.67% | 6.16% |
| Validation 2025–2026 | 109 | 41.28% | 0.971 | −0.0076R | −0.83R | −0.84% | 7.81% |
| Zero-cost diagnostic | 240 | 43.33% | 1.147 | +0.0807R | +19.37R | +9.28% | 9.13% |

By year:

| Year | Trades | Win rate | Profit factor | Expectancy | Total R |
|---|---:|---:|---:|---:|---:|
| 2023 | 65 | 47.69% | 1.187 | +0.0968R | +6.29R |
| 2024 | 66 | 42.42% | 1.036 | +0.0250R | +1.65R |
| 2025 | 63 | 36.51% | 0.684 | −0.1823R | −11.49R |
| 2026 Jan–Nov | 46 | 47.83% | 1.529 | +0.2316R | +10.66R |

Exit mix overall: 108 stop losses, 54 TP2 hits, 78 time stops. Average holding period: 2.52 days.

Cost sensitivity for the score ≥ 50 candidate:

| Cost each side | Profit factor | Expectancy |
|---:|---:|---:|
| 0 bps | 1.147 | +0.0807R |
| 5 bps | 1.112 | +0.0634R |
| 10 bps | 1.078 | +0.0463R |
| 15 bps | 1.045 | +0.0296R |
| 20 bps | 1.013 | +0.0132R |

Even with much cheaper execution, the edge is thin.

## Strategy-family comparison on development data

Tested on 2023–2024 only, with the same costs and portfolio limits:

| Variant | Trades | Win rate | Profit factor | Expectancy | Total R |
|---|---:|---:|---:|---:|---:|
| v1 momentum | 227 | 44.05% | 1.044 | +0.0267R | +6.06R |
| v1 score ≥ 50 | 131 | 45.04% | 1.107 | +0.0606R | +7.94R |
| v1 partial TP1 + breakeven | 241 | 54.36% | 0.967 | −0.0104R | −2.51R |
| v1 score ≥ 50 + partial TP1 | 134 | 54.48% | 1.001 | +0.0035R | +0.47R |
| Pullback reclaim | 81 | 39.51% | 0.905 | −0.0419R | −3.39R |
| 10-day Donchian breakout | 48 | 35.42% | 0.893 | −0.0716R | −3.44R |
| Oversold mean reversion | 19 | 47.37% | 1.041 | +0.0233R | +0.44R |

No family was robust enough to promote.

## Funding-rate check

A funding filter was also tested because Bybit perpetual positioning can matter:

- Score ≥ 50 plus funding ≤ +0.10% per interval:
  - development: 128 trades, PF 1.160, +0.0860R
  - validation: 107 trades, PF 1.015, +0.0152R
  - overall: 235 trades, PF 1.092, +0.0537R
- Score ≥ 50 plus negative funding only:
  - development: 20 trades, PF 1.898, +0.4261R
  - validation: 33 trades, PF 0.580, −0.2824R

The negative-funding result is a textbook overfit/regime failure: excellent in development, poor in validation. It was rejected. Funding is shown as context in live scans, not used as a hard promise.

## Live gate

Required before any small-live discussion:

- at least 100 backtest trades;
- profit factor at least 1.25 after costs;
- expectancy at least +0.10R;
- validation period positive;
- realised max drawdown below 15%;
- then a paper forward test with enough closed signals to judge.

Current candidate fails the profit-factor, expectancy and validation requirements.

## What would make this better?

Not more indicator soup. A credible v2 needs a different source of edge or better execution, declared before testing, for example:

- Bybit-specific derivatives positioning data with a clean historical record;
- market-breadth / BTC-dominance regime data;
- limit-entry modelling with honest fill rates;
- a genuinely different horizon or market-neutral construction.

Until then, the correct use is paper signals, journaling and learning — not real-money reliance.
