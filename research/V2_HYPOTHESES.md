# v2 research — predeclared hypotheses

Author: Ayomide Olaniran Timothy (@Ayomide9ja)
Declared: 19 Dec 2026, before running any v2 test below.

## Why this pass exists

v1.1 (long-only spot 4H momentum / relative strength, score ≥ 50) is roughly
break-even after costs: 240 trades, PF 1.045, +0.0296R expectancy overall,
but PF 0.971 / −0.0076R in 2025–2026 validation. It fails the live gate
(PF ≥ 1.25, expectancy ≥ +0.10R, ≥ 100 trades, validation positive,
max realised DD < 15%). The question for v2 is whether a genuinely different
construction — not indicator soup and not parameter-fishing — does better.

## Rules of this pass

- Spot, long-only, 1–4 day horizon. No leveraged shorts, no silent switch
  of market or horizon.
- Same data as v1: Binance Vision 4H spot proxy, fixed 24-pair universe,
  Jan 2023–Nov 2026. Same base costs: 15 bps adverse each side.
  Cost sensitivity at 0 / 10 / 15 / 25 bps per side for every variant.
- Development = 2023–2024, validation = 2025–2026, plus year-by-year.
  Honest caveat: the validation years were already seen during v1 work, so
  they are a discipline check, not a pristine untouched holdout. A variant
  that only works in one year, or only before costs, is a failure.
- Every predeclared variant is reported, including failures. No variant is
  re-tuned after seeing its result; a changed rule would be a new hypothesis
  needing fresh forward data.
- Portfolio limits unless a variant says otherwise: max 4 concurrent
  positions, 0.5% risk per trade, max 25% notional per coin, 2-day symbol
  cooldown after exit, pessimistic intrabar fills (stop before target).
- Promotion gate unchanged: PF ≥ 1.25, expectancy ≥ +0.10R, ≥ 100 trades,
  validation positive, max realised DD < 15%, all after 15 bps/side costs.
  Passing would still mean paper-only forward testing, not live money.

## Audit questions for v1 (quantify before proposing fixes)

1. Where does the money leak: exit mix, cost drag (zero-cost vs 15 bps),
   year concentration?
2. Is the score actually ranking quality, or just filtering volume?
3. How correlated is the book in practice: overlapping positions, same-day
   entries, symbol concentration?
4. Does signal quality vary with BTC regime strength and market breadth,
   i.e. is the binary BTC gate too crude?
5. How often do signals fire at all (realistic notification frequency)?

## Predeclared variants

### V2-A — Breadth-confirmed momentum
v1.1 exactly, plus two participation conditions at signal time:
market breadth (share of the 24-pair universe closing above its EMA50)
≥ 60%, and BTC 7-day return > 0.
*Hypothesis:* the binary BTC EMA gate admits late, narrow rallies where a
few alts run while the broad market rolls over. Requiring broad
participation should cut correlated false starts.

### V2-B — Cross-sectional volatility-adjusted relative strength
Drop the hand-weighted score. A coin must pass basic trend/safety gates
(BTC regime up; close > EMA20 > EMA50; RSI 52–70; extension ≤ 1.2 ATR;
volume ratio ≥ 1.0; ATR% 0.8–6.0; 7d relative strength vs BTC ≥ +3pp),
then candidates on that bar are ranked by relative strength per unit of
volatility: (7d RS in pp) / ATR%. Only the top 3 ranked candidates that bar
may enter. Max 2 concurrent positions, max 1 new entry per calendar day.
*Hypothesis:* ranking by risk-adjusted strength and capping concentration
beats an arbitrary points score and a 4-position correlated alt book.

### V2-C — Limit-pullback entry (honest fill accounting)
v1.1 signals, but entry is a limit order at signal close − 0.5 ATR, valid
for the next 6 bars (24h). Fill only if a later bar's low trades through
the limit; fill price = limit. Entry cost 10 bps adverse (fee, no assumed
price improvement beyond the limit), exit cost 15 bps. Stop stays at the
original structural stop; TP2 = filled entry + 2 × (filled entry − stop);
4-day time stop runs from the fill. Unfilled signals are counted and
reported, never silently dropped, and filled-vs-unfilled is reported so
adverse selection (only the losers fill) is visible.
*Hypothesis:* v1 chases strength at market after a strong close; demanding
a pullback improves entry price enough to matter after costs — if fills
are not adversely selected.

### V2-D — Trailing ATR (chandelier) exit
v1.1 entries and initial stop, but no fixed +2R target. Trailing stop =
highest close since entry − 2.0 × signal ATR, ratcheting up only, never
below the initial stop. Exit on trailing stop or 4-day time stop.
*Hypothesis:* fixed 2R caps the right tail that momentum continuation is
supposed to harvest, while 78/240 v1 trades died on the time stop; letting
winners run inside the same 4-day window should raise expectancy if the
entries have any real continuation edge.

### V2-E — Regime-adaptive switch: momentum up-regime, oversold bounce otherwise
One portfolio, two sleeves chosen by the BTC regime gate:
- BTC regime up: v1.1 momentum signals.
- BTC regime not up: oversold bounce only — coin EMA20 > EMA50 (own trend
  intact), RSI14 < 35, close ≥ 1.5 ATR below EMA20, bullish reclaim candle
  (close > open and close > prior close), volume ratio ≥ 1.2, stop =
  min(close − 1.25 ATR, 12-bar swing low − 0.10 ATR), TP = +1.5R,
  4-day time stop.
Max 4 concurrent positions across sleeves.
*Hypothesis:* a long-only book that only trades momentum in up-regimes sits
idle or buys tops in chop; mean reversion inside intact coin trends is the
complementary long-only edge in non-up regimes.

### V2-F — Concentration-capped v1.1
v1.1 exactly, but max 2 concurrent positions and max 1 new entry per
calendar day.
*Hypothesis:* four simultaneous alt longs are one correlated market bet;
capping concurrency forces selectivity toward the highest-scored signals
and should cut drawdown and correlated stop-outs.

### V2-G — Funding-capped, breadth-confirmed momentum (data permitting)
v1.1 plus perp funding ≤ +0.10% per interval at signal time (the one v1
filter that improved both periods) plus breadth ≥ 60% as in V2-A.
Only tested if a clean historical funding series can be obtained for the
universe; if not, reported as not tested rather than approximated.
*Hypothesis:* crowded-long positioning plus narrow breadth is where
continuation entries fail; excluding both should be additive.

## Decision rule

- If a variant passes the full gate, it becomes the v2 paper scanner
  (paper only, forward test next), with tests and docs.
- If none passes, the live paper scanner stays v1.1 unchanged, this
  research is published as-is, and the recommendation shifts to the next
  credible edge/data source instead of more rule tweaks on the same data.
