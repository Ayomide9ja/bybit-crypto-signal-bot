# Futures v2 research — predeclared hypotheses (scope update)

Author: Ayomide Olaniran Timothy (@Ayomide9ja)
Declared: 19 Dec 2026, before running any futures test below, after Ayomide
clarified: "What matter most is catching good trades with 5-40pips movement
so I can trade in futures."

## Scope change

- USDT perpetual futures are now in scope, **long and short**, because that
  is how Ayomide wants to trade. Still paper-only: Ayomide reviews and
  places any real trade himself. No credentials, no API keys, no order
  placement by this code.
- No leverage recommendation that risks liquidation. Signals state entry,
  invalidation/stop, TP1/TP2, max chase, expiry, and risk in R and % of
  account. Position size is derived from stop distance and account risk,
  never from a leverage multiple.
- "Pips" is ambiguous in crypto and Ayomide has been asked what he means
  (literal price points, 0.5%–4% moves, or 5%–40% moves). Until he
  answers, everything is framed in **percentage price movement and R
  multiples**, and target-move bands are tested explicitly.
  Literal tiny moves (e.g. $5–$40 on BTC, roughly 0.01%–0.1%) are expected
  to be eaten by fees/spread unless size or leverage is extreme; the
  target-band analysis below quantifies that instead of asserting it.

## Costs (futures, harsher than headline fees)

- Bybit USDT perpetual base tier is about 0.02% maker / 0.055% taker
  (checked Dec 2026). Modelled base cost: **8.5 bps adverse per side**
  (5.5 bps taker fee + 3 bps slippage/spread). Sensitivity at
  5.5 / 8.5 / 12 / 20 bps per side.
- Funding: charged/credited at each settlement while a position is open,
  using historical Binance perp funding as a proxy where available
  (longs pay when funding > 0, shorts pay when funding < 0). If funding
  history is unavailable for a symbol, that variant reports it rather
  than assuming zero silently.
- Pessimistic intrabar fills: stop before target when both are touched
  in one bar. This matters most for the small-target variants.

## Discipline

- Same fixed 24-pair universe, Binance Vision proxy data, Jan 2023–Nov
  2026, development 2023–2024 vs validation 2025–2026, year-by-year.
  Validation years were already seen in v1 work: a discipline check, not
  a pristine holdout.
- Gate unchanged: PF ≥ 1.25, expectancy ≥ +0.10R, ≥ 100 trades,
  validation positive, max realised DD < 15%, after costs and funding.
  Passing still means paper forward test, not live money.
- All predeclared variants reported, including failures. No re-tuning
  after seeing results.

## Predeclared futures variants

### F1 — Symmetric trend / relative-strength long-short (4H, 1–4 days)
Mirror of v1.1 in both directions:
- Longs: v1.1 rules exactly (BTC up-regime, trend stack up, 7d RS ≥ +3pp,
  RSI 52–70, not stretched, near 10d high, volume ≥ 1.10×, score ≥ 50).
- Shorts: BTC down-regime (close < EMA50 and EMA20 < EMA50), coin trend
  stack down (close < EMA20 < EMA50, EMA50 falling), 7d RS vs BTC ≤ −3pp
  (BTC itself: 7d return ≤ −3%), 3d return negative, RSI 30–48, close no
  more than 1.2 ATR below EMA20, within 5% above the 10d low, volume
  ≥ 1.10×, mirrored score ≥ 50.
- Stop: structural (long: min(entry − 1.25 ATR, swing low − 0.10 ATR);
  short mirrored). TP2 = 2R, 4-day time stop, max chase 0.5 ATR.
- Funding guard: no long if funding > +0.10%/interval, no short if
  funding < −0.10%/interval (crowded-side entries excluded), where
  funding history exists.
- Max 4 concurrent, max 2 per direction, 0.5% risk/trade, 2-day cooldown.
*Hypothesis:* v1 only traded half the market (longs in up-regimes); the
mirror short book in down-regimes is the missing half of the same edge,
and futures make it tradable without borrowing spot.

### F2 — Donchian breakout / breakdown (4H, 1–4 days)
Close beyond the prior 10-day high (long) or low (short), EMA20/EMA50
aligned with direction, RS sign aligned, RSI 55–75 long / 25–45 short,
volume ≥ 1.30×, extension ≤ 2 ATR, stop 1.5 ATR (capped at breakout
level ∓ 0.25 ATR), TP 2R, 4-day time stop, max 4 concurrent.
*Hypothesis:* volatility-expansion breakouts in both directions catch the
large directional moves futures traders actually get paid on, instead of
continuation entries after strength is already extended.

### F3 — Regime-adaptive: trend in trend, mean reversion in neutral (4H)
- BTC trend regime (EMA20/EMA50 separation ≥ 0.5% either way): F1 trend
  sleeve in the regime direction only.
- Neutral regime (separation < 0.5%): extremes only — long RSI < 30 and
  ≥ 1.5 ATR below EMA20 with bullish reclaim candle; short RSI > 70 and
  ≥ 1.5 ATR above EMA20 with bearish rejection candle; volume ≥ 1.2×;
  stop 1.25 ATR structural, TP 1.5R, 4-day time stop.
*Hypothesis:* one style forced on every regime is why v1 whipsaws; trend
entries belong in trends and fade entries belong in ranges.

### F4 — Small-target intraday trend pullback (1H, ≤ 24h) — the "pips" test
BTC/ETH/SOL/XRP/DOGE only (liquidity), 1H candles:
- Direction from 1H EMA50 slope stack (close vs EMA20 vs EMA50) plus BTC
  1H regime alignment for alts.
- Entry on pullback reclaim: price within ±0.5 ATR of EMA20, RSI 45–60
  long / 40–55 short, reclaim candle in trade direction.
- Fixed percentage targets, two predeclared bands:
  F4a: TP +0.5% / SL −0.5% (1R). F4b: TP +1.0% / SL −0.5% (2R).
- 24h time stop, max 2 concurrent, futures costs + funding.
*Hypothesis to test honestly:* small intraday target bands survive futures
fees/funding/slippage. Expected failure mode: round-trip cost ≈ 0.17% is
a third of a 0.5% target before slippage variance, so win rate must be
unrealistically high.

### Target-band analysis (descriptive, on F1 entries)
For every F1 entry, measure maximum favourable/adverse excursion over
24h and 4 days, and hit rates for favourable bands of
0.1 / 0.25 / 0.5 / 1 / 2 / 4% before an adverse move of 0.5% / 1%.
This answers "what size move is realistically catchable" with data,
whichever meaning of "pips" Ayomide confirms.

## Decision rule

Same as the spot pass: pass the full gate → v2 paper scanner (futures
long/short signal cards, paper only). Fail → publish honestly, keep the
scheduled paper scanner unchanged unless Ayomide chooses otherwise, and
recommend the next credible edge/data source.

## Addendum — literal 5-40 chart points (declared before points testing)

Ayomide clarified he means literal 5-40 price points on the chart, and
confirmed top altcoin futures too, not only BTC/ETH.

- Literal points are symbol-dependent. On BTC near $47k, 5-40 points is
  roughly 0.01%-0.085% — likely smaller than round-trip taker
  fees/spread/slippage. On ETH it is a much larger % move; on low-priced
  alts 5-40 points can be enormous or impossible. Every candidate must
  therefore be translated into points, % move, ATR multiple, R, estimated
  fees/funding/slippage, and net move after costs. Setups whose target
  does not clear costs by a sensible margin are rejected even if they
  match 5-40 literal points on a high-priced coin. Low-priced alts are
  sized in %/ATR/R with the point equivalent shown, never forced into
  literal points.
- Opportunities are ranked across the universe; correlated concurrent
  exposure is capped (already in F1: max 4, max 2 per direction).

### P1 — Literal-point targets on BTC/ETH (1H entries)
Same 1H trend-pullback entries as F4, BTC/ETH only, with literal point
targets: TP/SL = 20/20, 40/40, and 40/20 points. Tested under three cost
scenarios per side: 2 bps (maker both sides, optimistic), 4 bps
(maker entry / taker exit mix), 8.5 bps (taker + slippage base case).
Funding included. 24h time stop.
*Hypothesis to test honestly:* net-positive 20-40 point BTC/ETH moves
exist after realistic costs. Expected result on BTC: a 40-point target
is ~0.085% while taker round-trip cost alone is ~0.17%, so even a 100%
win rate loses; only maker execution could change that, and maker fills
on 1H bars cannot be assumed.

### P2 — Points translation table
For every universe symbol at the latest close: what 5/20/40 points mean
in % and ATR terms, and the minimum target move (points and %) needed
for round-trip taker cost to be under one third of the target.
