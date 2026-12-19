# Strategy: relative-strength continuation, paper-first

## Idea in one sentence

When BTC is in a 4H uptrend, buy liquid coins that are already trending up, outperforming BTC, attracting expanding volume, and are strong without being stretched — then exit at +2R, at the stop, or after 4 days.

## Why this family?

The bot is not trying to predict news or catch bottoms. It tests a specific, mechanical claim:

> Coins showing relative strength inside a healthy BTC regime continue far enough within 1–4 days to reach +2R more often than the roughly 33.3% break-even rate implied by a 2R target, after fees and slippage.

The backtest says the current version does **not** prove that claim strongly enough for live money. It remains a paper/research candidate.

## Universe

Live scan:

- USDT spot pairs only
- top 40 by 24h turnover
- minimum 24h turnover: 3,000,000 USDT by default
- spread no wider than 0.30% when bid/ask are available
- stablecoins, fiat pairs, leveraged tokens and tokenised stocks/ETFs excluded
- if OKX fallback data is used, only established pairs normally listed on Bybit spot are scanned

Backtest universe is fixed in code (`BACKTEST_SYMBOLS`) to avoid using today's winners as if they were known in 2023.

## Signal gates

All gates must pass on a **closed 4H candle**:

1. **BTC regime:** BTC close above its 4H EMA50 and EMA20 above EMA50.
2. **Coin trend:** close above EMA20, EMA20 above EMA50, and EMA50 rising versus 6 bars ago.
3. **Relative strength:** coin's 7-day return at least 3 percentage points above BTC's 7-day return. For BTC itself, 7-day return at least +3%.
4. **Short momentum:** 3-day return positive.
5. **RSI:** RSI14 between 52 and 70.
6. **Not stretched:** close no more than 1.2 ATR14 above EMA20.
7. **Near strength:** close no more than 5% below the 10-day high.
8. **Volume:** average quote volume over the last 6 bars at least 1.10× the prior 42-bar average.
9. **Volatility:** ATR14 between 0.8% and 6.0% of price.
10. **Quality score:** score at least 50/100 in the v1.1 candidate.

## Score

The score ranks candidates; it does not override a failed gate.

- 7-day relative strength vs BTC: up to 35 points
- EMA20/EMA50 trend separation: up to 20 points
- volume expansion: up to 20 points
- proximity to the 10-day high: up to 15 points
- RSI closeness to 60: up to 10 points

## Entry, stop and targets

- **Planned entry:** signal candle close.
- **Entry zone:** planned entry to planned entry + 0.30 ATR.
- **Do not chase above:** planned entry + 0.50 ATR.
- **Stop loss:** the lower of planned entry − 1.25 ATR and the 12-bar swing low − 0.10 ATR.
- **Stop width filter:** skip if risk is below 1.5% or above 10% of entry.
- **TP1:** +1R.
- **TP2:** +2R.
- **Time stop:** exit after 24 4H bars (4 days) if neither stop nor TP2 is hit.
- **Backtest entry:** next 4H open after the signal; skip if it gaps above the max chase price or if reward/risk to TP2 falls below 1.70.

TP1 is shown for optional scale-out research. The headline backtest holds the full position to TP2, stop or time stop because the tested partial-exit variant performed worse in development data.

## Position sizing and portfolio limits

- Default risk: 0.5% of account at the stop.
- Maximum concurrent positions: 4.
- Maximum total planned open risk at default settings: about 2%.
- Maximum notional in one coin: 25% of account.
- Spot only; no leverage.
- Two-day cooldown on a symbol after an exit in the backtest.

Example: on a 1,000 USDT account at 0.5% risk, planned loss at the stop is about 5 USDT before fees/slippage. If the stop is 4% below entry, position notional is about 125 USDT.

## Funding context

The live scanner also fetches perpetual funding where available and warns when funding is above +0.10% per interval, a crowded-long sign.

Funding is currently **context, not a hard gate**. A negative-funding variant looked strong in 2023–2024 development data and then failed badly in 2025–2026 validation, so it was rejected rather than curve-fitted into the bot.

## Known weaknesses

- Momentum continuation can buy local tops after a vertical bounce.
- BTC regime filters lag sharp reversals.
- Altcoins are highly correlated; four positions can still be one market bet.
- 4H bar backtests cannot see intrabar path; the simulator pessimistically assumes the stop fills before the target when both are touched in one bar.
- Historical backtest prices are a Binance Vision proxy, not Bybit fills.
- Fees, spread, slippage, outages and pair delistings can make live results worse.
