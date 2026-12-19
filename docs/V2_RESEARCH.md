# v2 research: was v1 the best possible?

Author: Ayomide Olaniran Timothy (@Ayomide9ja) · 19 Dec 2026

## Direct answer

No — v1 was not the best possible construction. Trading only long spot in
BTC up-regimes throws away half the market, and the audit below shows the
4-position correlated alt book and crowded late-regime entries were real
leaks. The futures long/short version (F1) is materially better.

But **no variant in this pass passes the live gate** (PF ≥ 1.25,
expectancy ≥ +0.10R, ≥ 100 trades, validation positive, max DD < 15%
after costs). So nothing here is promoted to live money, and the
scheduled paper scanner is unchanged until I decide otherwise. The honest
upgrade path is a paper forward test of the best candidate, not more
rule-tuning on the same history.

Hypotheses were written down before testing:
`research/V2_HYPOTHESES.md` (spot) and `research/FUTURES_HYPOTHESES.md`
(futures long/short, literal-points addendum). Every predeclared variant
is reported below, including the failures. Data: Binance Vision proxy,
fixed 24-pair universe, Jan 2023–Nov 2026, development 2023–2024 vs
validation 2025–2026. Caveat: validation years were already seen during
v1 work, so they are a discipline check, not a pristine holdout.

## Audit: why v1.1 is weak (quantified)

Baseline reproduced exactly: 240 trades, PF 1.045, +0.0296R, validation
PF 0.971 / −0.0076R, max DD 10.24%, t-stat 0.38 (indistinguishable from
zero). ~5.1 trades/month; 438 signals generated, 198 skipped for
capacity.

- **Costs eat most of the gross edge.** Zero-cost expectancy +0.0807R
  falls to +0.0296R at 15 bps/side and −0.0094R at 25 bps/side.
- **Exit mix:** 108 stop-outs (−1.03R avg), 54 TP2 hits (+1.89R avg),
  78 time stops (+0.20R avg). The fixed 2R target is not obviously the
  leak — the trailing-exit test (V2-D) was worse.
- **Score ranks weakly.** Score 50–60: PF 1.012; 60–70: PF 1.038;
  70+: PF 1.179 / +0.094R (41 trades). The floor filters volume more
  than it finds quality.
- **Crowded regime entries lose.** 177 of 240 trades fired when market
  breadth was ≥ 80% (nearly everything already above its EMA50); those
  returned PF 0.954 / −0.018R. The binary BTC gate admits late, narrow,
  crowded rallies. (Requiring breadth ≥ 60% did not fix it — V2-A was
  worse — because breadth ≥ 60% still admits the crowded ≥ 80% bucket.)
- **Correlation is the clearest leak.** Expectancy by concurrent
  positions at entry: 1 position +0.200R, 2: +0.053R, 3: −0.163R,
  4: −0.095R. Four alt longs are one market bet entered four times.
  51 days had multiple entries.
- **Year concentration:** 2025 was −0.182R/trade (PF 0.684); 2026
  Jan–Nov was +0.232R (PF 1.529). Any "edge" that is one good year is
  not yet an edge.

## Spot variants (15 bps/side costs)

| Variant | Trades | PF | Exp | Validation PF/Exp | Max DD | Gate |
|---|---:|---:|---:|---|---:|---|
| v1.1 baseline | 240 | 1.045 | +0.030R | 0.971 / −0.008R | 10.2% | FAIL |
| V2-A breadth-confirmed | 211 | 0.977 | −0.006R | 0.985 / −0.000R | 10.4% | FAIL |
| V2-B cross-sectional vol-adj RS | 380 | 0.825 | −0.100R | 0.684 / −0.188R | 21.1% | FAIL |
| V2-C limit-pullback entry | 220 | 1.011 | +0.014R | 0.991 / +0.003R | 11.5% | FAIL |
| V2-D trailing ATR exit | 259 | 0.887 | −0.043R | 0.820 / −0.073R | 13.3% | FAIL |
| V2-E regime-adaptive bounce | 273 | 0.942 | −0.025R | 0.870 / −0.063R | 12.7% | FAIL |
| V2-F concentration-capped (max 2, 1/day) | 165 | 1.073 | +0.043R | 1.029 / +0.020R | 7.2% | FAIL |
| V2-G funding-cap + breadth | 211 | 1.023 | +0.019R | 1.019 / +0.018R | 9.8% | FAIL |

Notes: V2-C filled 220 of 284 limit orders (64 expired unfilled) and
still did not beat market entry — adverse selection is real: the
pullbacks that fill are disproportionately the ones that keep falling.
V2-E's oversold-bounce sleeve lost badly on its own (33 trades,
PF 0.415, −0.423R): buying dips in a BTC down-regime is catching knives.
V2-F is the best spot variant and confirms the correlation diagnosis,
but PF 1.073 / +0.043R is still far from the gate.

## Futures long/short variants (8.5 bps/side + funding)

Costs: 5.5 bps taker fee + 3 bps slippage assumption per side, plus
historical funding charged/credited at settlements (23/24 symbols had
funding history; PEPE did not). Sensitivity at 5.5/8.5/12/20 bps.

| Variant | Trades | PF | Exp | Validation PF/Exp | Max DD | Gate |
|---|---:|---:|---:|---|---:|---|
| F1 symmetric trend long/short | 252 | 1.128 | +0.067R | 1.273 / +0.128R | 8.0% | FAIL |
| F2 Donchian breakout/breakdown | 135 | 0.829 | −0.129R | 0.710 / −0.221R | 14.3% | FAIL |
| F3 regime-adaptive (trend/neutral fade) | 496 | 0.771 | −0.127R | 0.762 / −0.129R | 32.8% | FAIL |
| F4a 1H intraday TP 0.5% / SL 0.5% | 2,186 | 0.403 | −0.366R | 0.407 / −0.360R | 69.2% | FAIL |
| F4b 1H intraday TP 1.0% / SL 0.5% | 2,095 | 0.562 | −0.327R | 0.595 / −0.302R | 63.8% | FAIL |

**F1 is the best candidate found.** Longs: 172 trades, PF 1.138,
+0.072R. Shorts: 80 trades, PF 1.106, +0.057R — the short book the spot
bot could never trade is genuinely additive. Validation (2025–2026) is
PF 1.273 / +0.128R, which clears the gate on its own; the full period
does not (PF 1.128, +0.067R, t-stat 0.87), development is only
PF 1.015, and 2026 (+0.280R, PF 1.702) carries the result while 2025
was negative. That profile — strong recent year, weak development — is
exactly what overfitting and regime luck look like, so F1 earns a paper
forward test, not live money and not a victory lap. Cost sensitivity is
reassuring: PF 1.151 at 5.5 bps, 1.102 at 12 bps, 1.046 at 20 bps.
Funding cost over the test was about −$80 on a $10k account.

F4 settles the small-target intraday question: at 1H with 0.5–1.0%
targets, expectancy is −0.33R to −0.37R per trade across 2,000+ trades.
Round-trip cost (~0.17%) is a third of a 0.5% target, and the entry
signal has no edge at that horizon to pay it. Shorter-horizon futures
scalping with this signal family fails because of costs and noise, in
every year, at every cost level tested.

## Literal 5–40 chart points: the maths

I clarified I mean literal price points. Points are symbol-dependent
(latest closes, Nov 2026):

| Symbol | Close | 5 pts | 20 pts | 40 pts | Round-trip taker cost | Min sensible target* |
|---|---:|---:|---:|---:|---:|---:|
| BTCUSDT | 59,613 | 0.008% | 0.034% | 0.067% | ~101 pts | ~304 pts (0.51%) |
| ETHUSDT | 1,665 | 0.30% | 1.20% | 2.40% | ~2.8 pts | ~8.5 pts (0.51%) |
| SOLUSDT | 72.57 | 6.9% | 27.6% | 55.1% | ~0.12 pts | ~0.37 pts |
| XRPUSDT | 0.943 | 530% | — | — | — | 0.0048 pts |
| DOGEUSDT | 0.059 | 8,427% | — | — | — | 0.0003 pts |

\* Target where round-trip taker cost (17 bps) is under one third of the
target. Full 24-symbol table in `research/points_results.json`.

Tested literally (BTC/ETH 1H entries, TP/SL in points):

- **BTC 20–40 points cannot work taker-side.** A 40-point target is
  0.067% while round-trip cost alone is ~0.17% (~101 points). Even a
  100% win rate loses money. In simulation, BTC point trades were
  PF 0.10–0.20 at maker costs and mostly untradeable (negative net
  reward) at taker costs. Chasing 5–40 point BTC moves is paying fees
  to the exchange, whatever the signal quality.
- **ETH points are big enough to clear fees** (40 pts = 2.4%) but the
  1H pullback entries still lost (PF 0.62–0.82 across bands/costs):
  a 20-point stop sits inside normal 1H noise, so trades stop out
  before the move develops. The problem moves from fees to stop
  placement — points must be set from ATR, not fixed numbers.
- **Low-priced alts:** literal points are meaningless (5 points on XRP
  is 530%). Alt signals must be framed in %/ATR/R with the point
  equivalent shown.

**Minimum realistic net move:** target at least ~0.5% of price
(cost < ⅓ of target), preferably ≥ 1% with a structural stop, on a
4H/1–4 day horizon. On BTC at ~$59.6k that is ~300+ points minimum,
not 5–40. F1's median favourable excursion was +2.8% in 24h and +5.9%
over 4 days — the catchable moves in this market are percentage moves,
and the signal card should say so in points, %, ATR and R together,
rejecting any setup whose target does not clear costs by a sensible
margin.

## Decision and next step

- **No variant passes the gate. The scheduled paper scanner stays as
  v1.1 spot, unchanged, for now.**
- Best candidate for the next paper forward test: **F1 symmetric
  futures long/short** (4H, 1–4 days, max 4 concurrent / 2 per
  direction, funding guard, ~5–6 trades/month), with every signal
  translated into points / % / ATR / R and net-after-costs, and a
  cost-clearance filter (target ≥ ~0.5% and ≥ 3× round-trip cost).
  Switching the paper scanner to F1 is my decision to make; it is a
  paper test either way, with the same journaling discipline and a
  predeclared review after 50 closed paper signals or 8 weeks.
- What would actually move the needle next is better data/edge, not
  more rules on this history: Bybit-specific perp positioning
  (funding + open interest + long/short ratio with clean history),
  order-book/liquidation data, or a genuinely different horizon.
  More indicator combinations on 2023–2026 4H bars will mostly
  manufacture backtest fiction.

Machine-readable results: `research/v2_results.json`,
`research/futures_results.json`, `research/points_results.json`.
Reproduce with `research/v2_research.py`, `research/futures_research.py`,
`research/points_research.py` (cached market data excluded from GitHub).
