#!/usr/bin/env python3
"""Compare a small set of predeclared strategy families on development data.

The point is to avoid endless parameter tuning. Five economically distinct
ideas are tested on 2023-2024 only:

1. v1 momentum/relative-strength continuation
2. v1 with a quality-score floor
3. v1 with a +1R scale-out and breakeven stop
4. relative-strength pullback reclaim (buy the dip inside an uptrend)
5. 10-day Donchian breakout
6. oversold mean reversion inside a BTC uptrend

Only a variant that looks robust in development should be checked once on
2025-2026 validation data. A good-looking validation result after searching
many variants would still not be proof of a live edge.
"""

from __future__ import annotations

import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bybit_signal_bot import (  # noqa: E402
    BACKTEST_SYMBOLS,
    BAR_MS,
    evaluate_signal,
    load_backtest_candles,
    pct_change,
    run_backtest,
    summarise_trades,
    utc_iso,
)


def base_metrics(symbol, candles, ind, index, btc_candles, btc_ind, btc_index_by_ts):
    """Reuse v1 metrics, then apply a different family's gates."""
    result = evaluate_signal(
        symbol, candles, ind, index, btc_candles, btc_ind, btc_index_by_ts
    )
    return result


def finish(result, failed, stop_loss=None, reward_r=2.0):
    entry = result["entry_zone_low"]
    if stop_loss is not None:
        result["stop_loss"] = stop_loss
    risk = entry - result["stop_loss"]
    risk_pct = risk / entry * 100 if entry else 999
    if risk <= 0 or risk_pct > 10:
        failed.append("stop wider than 10%")
    if risk_pct < 1.5:
        failed.append("stop tighter than 1.5%")
    result["risk_pct"] = round(risk_pct, 3)
    result["take_profit_1"] = entry + risk
    result["take_profit_2"] = entry + reward_r * risk
    result["reward_risk_to_tp2"] = reward_r
    result["reasons_failed"] = failed
    result["is_signal"] = not failed
    return result


def pullback_evaluator(symbol, candles, ind, index, btc_candles, btc_ind, btc_index_by_ts):
    result = base_metrics(symbol, candles, ind, index, btc_candles, btc_ind, btc_index_by_ts)
    if "close" not in result:
        return result
    candle = candles[index]
    atr = result["atr14"]
    recent_high = max(c.high for c in candles[index - 17:index + 1])
    swing_low = min(c.low for c in candles[index - 11:index + 1])
    failed = []
    if not result["btc_regime_ok"]:
        failed.append("BTC regime is not an uptrend")
    if not (result["ema20"] > result["ema50"]):
        failed.append("EMA20 is not above EMA50")
    if symbol != "BTCUSDT" and result["relative_strength_7d_pp"] < 3:
        failed.append("relative strength below +3pp")
    if not (-0.30 <= result["extension_atr"] <= 0.50):
        failed.append("close is not in the EMA20 pullback zone")
    if recent_high - candle.close < 1.0 * atr:
        failed.append("no meaningful pullback from the 3d high")
    if not (candle.close > candle.open and candle.close > candles[index - 1].high):
        failed.append("no bullish reclaim candle")
    if not (45 <= result["rsi14"] <= 62):
        failed.append("RSI outside 45-62")
    if result["volume_ratio"] < 0.90:
        failed.append("volume ratio below 0.90x")
    if not (-12 <= result["distance_below_10d_high_pct"] <= -3):
        failed.append("not 3%-12% below the 10d high")
    stop = min(candle.close - 1.25 * atr, swing_low - 0.10 * atr)
    return finish(result, failed, stop_loss=stop, reward_r=2.0)


def breakout_evaluator(symbol, candles, ind, index, btc_candles, btc_ind, btc_index_by_ts):
    result = base_metrics(symbol, candles, ind, index, btc_candles, btc_ind, btc_index_by_ts)
    if "close" not in result:
        return result
    candle = candles[index]
    atr = result["atr14"]
    prior_high = max(c.high for c in candles[index - 60:index])
    failed = []
    if not result["btc_regime_ok"]:
        failed.append("BTC regime is not an uptrend")
    if candle.close <= prior_high:
        failed.append("no 10d high breakout close")
    if not (result["ema20"] > result["ema50"]):
        failed.append("EMA20 is not above EMA50")
    if symbol != "BTCUSDT" and result["relative_strength_7d_pp"] < 0:
        failed.append("relative strength is negative")
    if not (55 <= result["rsi14"] <= 75):
        failed.append("RSI outside 55-75")
    if result["volume_ratio"] < 1.30:
        failed.append("volume ratio below 1.30x")
    if result["extension_atr"] > 2.0:
        failed.append("breakout is stretched >2 ATR above EMA20")
    stop = max(candle.close - 1.50 * atr, prior_high - 0.25 * atr)
    return finish(result, failed, stop_loss=stop, reward_r=2.0)


def mean_reversion_evaluator(symbol, candles, ind, index, btc_candles, btc_ind, btc_index_by_ts):
    result = base_metrics(symbol, candles, ind, index, btc_candles, btc_ind, btc_index_by_ts)
    if "close" not in result:
        return result
    candle = candles[index]
    atr = result["atr14"]
    swing_low = min(c.low for c in candles[index - 11:index + 1])
    failed = []
    if not result["btc_regime_ok"]:
        failed.append("BTC regime is not an uptrend")
    if not (result["ema20"] > result["ema50"]):
        failed.append("EMA20 is not above EMA50")
    if not (-2.0 <= result["extension_atr"] <= -0.5):
        failed.append("close is not 0.5-2 ATR below EMA20")
    if result["rsi14"] > 38:
        failed.append("RSI is not oversold enough")
    if result["return_3d_pct"] >= 0:
        failed.append("3d return is not negative")
    if not (candle.close > candle.open and candle.close > candles[index - 1].close):
        failed.append("no bullish reversal candle")
    if result["volume_ratio"] < 1.0:
        failed.append("volume ratio below 1.0x")
    stop = min(candle.close - 1.25 * atr, swing_low - 0.10 * atr)
    return finish(result, failed, stop_loss=stop, reward_r=1.5)


def truncate(candles_by_symbol, end_ms):
    return {
        symbol: [c for c in rows if c.ts <= end_ms]
        for symbol, rows in candles_by_symbol.items()
    }


def main() -> int:
    candles = load_backtest_candles(
        BACKTEST_SYMBOLS, "2023-01", "2026-11", ROOT / "data" / "cache"
    )
    dev_end = int(datetime(2024, 12, 31, 23, 59, tzinfo=timezone.utc).timestamp() * 1000)
    dev_candles = truncate(candles, dev_end)

    variants = [
        ("v1_momentum", {}),
        ("v1_score50", {"min_score": 50}),
        ("v1_partial_tp1", {"exit_mode": "partial_tp1_breakeven"}),
        ("v1_score50_partial", {"min_score": 50, "exit_mode": "partial_tp1_breakeven"}),
        ("pullback_reclaim", {"evaluator": pullback_evaluator}),
        ("donchian_breakout", {"evaluator": breakout_evaluator}),
        ("mean_reversion", {"evaluator": mean_reversion_evaluator, "min_reward_risk": 1.30}),
    ]

    report = {}
    for name, kwargs in variants:
        result = run_backtest(dev_candles, cost_bps=15, **kwargs)
        summary = summarise_trades(result["trades"])
        report[name] = summary
        print(
            f"{name}: trades={summary.get('trades', 0)} win%={summary.get('win_rate_pct')} "
            f"PF={summary.get('profit_factor')} expectancy={summary.get('expectancy_r')}R "
            f"total={summary.get('total_r')}R maxDD={summary.get('max_drawdown_realised_equity_pct')}% "
            f"exits={summary.get('exit_reasons')}"
        )

    output = ROOT / "research" / "variant_development_results.json"
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
