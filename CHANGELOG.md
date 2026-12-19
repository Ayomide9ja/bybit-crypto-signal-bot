# Changelog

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
