# Changelog

## v2 research — 19 Dec 2026

- Ran a predeclared v2 research pass after challenging whether v1 was the
  best possible construction: quantified v1 audit (cost drag, crowded
  breadth ≥ 80% entries, correlated 3–4 position book), seven spot
  variants, five futures long/short variants, and a literal 5–40
  chart-points test. Hypotheses declared before testing in
  `research/V2_HYPOTHESES.md` and `research/FUTURES_HYPOTHESES.md`.
- **No variant passes the live gate** (PF ≥ 1.25, expectancy ≥ +0.10R,
  ≥ 100 trades, validation positive, DD < 15% after costs). Scheduled
  paper scanner unchanged.
- Best candidate: F1 symmetric futures long/short (252 trades, PF 1.128,
  +0.067R; validation PF 1.273, +0.128R) — paper forward test candidate,
  not live money. Small-target 1H intraday and literal BTC point targets
  fail after costs; minimum sensible target ~0.5% of price.
- Full write-up in `docs/V2_RESEARCH.md`; machine-readable results in
  `research/v2_results.json`, `research/futures_results.json`,
  `research/points_results.json`.

## Personalization — 19 Dec 2026

- Personalized the project as Ayomide Olaniran Timothy's (@Ayomide9ja) Bybit crypto signal bot across the README, source header and backtest metadata.

## v1.1.0 — 19 Dec 2026

- Backtested v1 on Jan 2023–Nov 2026 4H data with fees/slippage: it failed the live gate.
- Compared momentum, score-filtered momentum, partial-exit, pullback-reclaim, Donchian breakout, mean-reversion and funding-filter variants.
- Set the default paper candidate to score ≥ 50, the least-bad variant, while keeping the explicit **paper-only** decision because validation was slightly negative.
- Added market-context output, funding-rate context and crowded-long warnings to live scans.
- Restricted OKX fallback scans to established pairs normally listed on Bybit spot and excluded tokenised stocks/ETFs.

## v1.0.0 — 19 Dec 2026

- Built a paper-first, long-only spot swing signal scanner for liquid USDT pairs.
- Bybit public market data is tried first, with a clearly labelled OKX public-data fallback when Bybit is unreachable from the machine running the bot.
- Signals include entry zone, max chase price, stop loss, TP1 (+1R), TP2 (+2R), 4-day time stop, score, reasons and position-size example.
- Added a portfolio backtester with next-bar entry, pessimistic intrabar fills, fees/slippage, position limits and a zero-cost diagnostic.
- No API keys, no order placement and no leverage.
