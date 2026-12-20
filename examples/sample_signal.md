# Sample signal card (illustrative only)

```text
LONG PAPER SIGNAL: SOLUSDT  score 68.4/100
  Signal candle closed: 2026-12-19 12:00 UTC
  Entry zone: 61.2000 - 61.6500 USDT
  Do not chase above: 61.9500 USDT
  Stop loss: 58.7000 USDT (4.08% from planned entry)
  TP1 (+1R): 63.7000 USDT
  TP2 (+2R): 66.2000 USDT
  Time stop / expiry: 2026-12-23 12:00 UTC
  Size example on $1,000: 2.00000 coins (~$122.40), risk at stop ~$5.00
  Why: RS7d +8.40pp vs BTC, RSI 61.2, volume 1.46x, 1.80% below 10d high
  Funding: 0.01000% per interval
  TP1 move: +2.5 points (+4.08%, +1.67 ATR, +1.00R)
  TP2 move: +5.0 points (+8.17%, +3.33 ATR, +2.00R)
  Est. costs: fees $0.13 + slippage/spread $0.07 + funding $0.10
    (assumed 8 settlements)
  Net at TP1: $4.70 (+0.94R) | Net at TP2: $9.70 (+1.94R)
```

Short signals mirror this: entry zone below the signal close, "do not
chase below" the max chase price, stop above entry, TP1/TP2 below entry.

This is a format example with invented numbers. It is not a current
recommendation. A real signal still needs checking on Bybit for pair
availability, live price, spread and funding. F1 is paper-only because it
failed the full live gate in backtesting (PF 1.128 overall, validation
PF 1.273); review after 50 closed paper signals or 8 weeks.
