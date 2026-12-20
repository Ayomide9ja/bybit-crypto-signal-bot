# Paper forward-test plan

## Purpose

Find out whether the F1 symmetric futures long/short candidate (switched on 20 Dec 2026) behaves in live market conditions the way the backtest suggests, without risking real money. F1 failed the full live gate (PF 1.128 overall, validation PF 1.273), so this is a paper forward test, reviewed after 50 closed paper signals or 8 weeks.

## Rules

1. Run the scan after a 4H candle closes. Do not scan repeatedly inside the same candle looking for a signal you like.
2. Record every signal the bot produces. No cherry-picking.
3. Paper entry is the next 4H open if it has not passed the direction-aware max chase price (longs: at or below; shorts: at or above); otherwise the signal is skipped and recorded as skipped.
4. Paper exit is stop loss, TP2, or the 4-day time stop, whichever comes first. If stop and TP2 are touched in the same 4H bar, record the stop first.
5. Charge 8.5 bps adverse cost on entry and exit (5.5 bps taker fee + 3 bps slippage/spread) plus actual funding settlements in the journal, unless actual Bybit fees/spread/funding are recorded.
6. Maximum 4 concurrent paper positions, maximum 2 per direction. Risk 0.5% of the assumed 1,000 USDT paper account per trade.
7. Do not change rules mid-test. Any rule change starts a new version and a new journal.

## Minimum evidence before reconsidering live money

- At least 50 closed paper signals, and
- at least 8 weeks of forward testing, and
- positive expectancy after costs, and
- no single trade or single week explaining all the profit, and
- drawdown behaviour I can actually tolerate.

Even then, the next step would be a tiny-live test with money whose loss would not matter — not full size.

## Stop conditions

Stop and reassess if:

- paper expectancy is negative after 30 closed signals;
- realised drawdown exceeds 10% of the paper account;
- signals repeatedly gap through stops or cannot be filled near the entry zone on Bybit;
- the data source disagrees materially with Bybit prices.

## Journal fields

The scanner appends signals to `signals/paper_journal.json` when `--paper-file` is used. Record the outcome for each signal:

- entry filled or skipped, and why
- actual paper entry price
- exit reason and price
- R multiple after costs
- maximum favourable and adverse excursion if available
- notes on news, funding or market regime
