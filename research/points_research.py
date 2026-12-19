#!/usr/bin/env python3
"""Ayomide's Bybit crypto signal bot — literal chart-points research.

Author: Ayomide Olaniran Timothy (@Ayomide9ja)

Ayomide clarified that by "5-40 pips" he means literal 5-40 price points
on the chart, across BTC/ETH and top altcoin futures. Literal points are
symbol-dependent, so this script:

1. Translates 5/20/40 points into % move and ATR terms for every universe
   symbol, with the minimum target needed for round-trip taker cost to be
   under one third of the target.
2. Tests literal-point targets (TP/SL 20/20, 40/40, 40/20 points) on
   BTC/ETH 1H trend-pullback entries (same entries as F4) under maker
   (2 bps/side), mixed (4 bps/side) and taker+slippage (8.5 bps/side)
   costs, funding included.

Paper/research only. No credentials, no order placement, no leverage
recommendation. Predeclared in research/FUTURES_HYPOTHESES.md addendum.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "research"))

from bybit_signal_bot import BACKTEST_SYMBOLS, indicators, load_backtest_candles  # noqa: E402
from futures_research import load_1h_candles, simulate_futures  # noqa: E402
from v2_research import gate_check, load_funding, split_summaries, summarise  # noqa: E402

COST_SCENARIOS = {"maker_2bps": 2.0, "mixed_4bps": 4.0, "taker_8.5bps": 8.5}
POINT_BANDS = [(20, 20), (40, 40), (40, 20)]


def translation_table(candles_by_symbol):
    """What literal points mean per symbol at the latest close."""
    rows = {}
    for symbol, candles in candles_by_symbol.items():
        if not candles:
            continue
        close = candles[-1].close
        atr = indicators(candles).atr14[-1]
        # Round-trip taker cost 17 bps; require it under 1/3 of target
        # => minimum target 51 bps of price.
        min_target_pct = 0.51
        rows[symbol] = {
            "latest_close": close,
            "atr14_4h_points": round(atr, 6) if atr else None,
            "points_as_pct": {
                f"{p}pts": round(p / close * 100, 4) for p in (5, 20, 40)
            },
            "round_trip_taker_cost_points": round(close * 0.0017, 4),
            "min_sensible_target_pct": min_target_pct,
            "min_sensible_target_points": round(close * min_target_pct / 100, 4),
        }
    return rows


def make_points_candidates(candles_1h, tp_points, sl_points):
    ind = {s: indicators(rows) for s, rows in candles_1h.items()}
    index = {s: {c.ts: i for i, c in enumerate(rows)}
             for s, rows in candles_1h.items()}

    def direction_at(symbol, ts):
        idx = index[symbol].get(ts)
        if idx is None or idx < 60:
            return 0, None, None
        ema20, ema50 = ind[symbol].ema20[idx], ind[symbol].ema50[idx]
        if ema20 is None or ema50 is None:
            return 0, None, None
        close = candles_1h[symbol][idx].close
        if close > ema20 > ema50:
            return 1, idx, ema20
        if close < ema20 < ema50:
            return -1, idx, ema20
        return 0, idx, ema20

    def candidates(ts, ctx):
        btc_dir, _, _ = direction_at("BTCUSDT", ts)
        if btc_dir == 0:
            return []
        out = []
        for symbol, rows in candles_1h.items():
            if any(p["symbol"] == symbol for p in ctx["positions"]):
                continue
            if any(c["symbol"] == symbol for c in ctx["pending"]):
                continue
            if ctx["cooldown_until"].get(symbol, 0) > ts:
                continue
            direction, idx, ema20 = direction_at(symbol, ts)
            if direction == 0 or direction != btc_dir or idx is None:
                continue
            candle = rows[idx]
            rsi = ind[symbol].rsi14[idx]
            atr = ind[symbol].atr14[idx]
            if rsi is None or atr is None or atr <= 0:
                continue
            if abs((candle.close - ema20) / atr) > 0.5:
                continue
            if direction > 0:
                if not (45 <= rsi <= 60):
                    continue
                if not (candle.close > candle.open
                        and candle.close > rows[idx - 1].high):
                    continue
            else:
                if not (40 <= rsi <= 55):
                    continue
                if not (candle.close < candle.open
                        and candle.close < rows[idx - 1].low):
                    continue
            entry_ref = candle.close
            out.append({
                "symbol": symbol, "direction": direction, "score": 50.0,
                "stop_loss": entry_ref - direction * sl_points,
                "take_profit": entry_ref + direction * tp_points,
                "max_chase_price": entry_ref + direction * 0.25 * atr,
                "features": {"tp_points": tp_points, "sl_points": sl_points,
                             "tp_pct_of_price": round(
                                 tp_points / entry_ref * 100, 4)},
            })
        return out

    return candidates, index


def main() -> int:
    candles_4h = load_backtest_candles(
        BACKTEST_SYMBOLS, "2023-01", "2026-11", ROOT / "data" / "cache")
    table = translation_table(candles_4h)
    for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT"):
        row = table[symbol]
        print(f"{symbol}: close={row['latest_close']} "
              f"5/20/40pts={row['points_as_pct']} "
              f"RT taker cost={row['round_trip_taker_cost_points']}pts "
              f"min sensible target={row['min_sensible_target_points']}pts "
              f"({row['min_sensible_target_pct']}%)")

    funding = load_funding(BACKTEST_SYMBOLS, ROOT / "data" / "cache" / "funding")
    symbols = ["BTCUSDT", "ETHUSDT"]
    candles_1h = load_1h_candles(symbols, ROOT / "data" / "cache" / "1h")
    timeline = sorted({c.ts for rows in candles_1h.values() for c in rows})

    report = {
        "author": "Ayomide Olaniran Timothy (@Ayomide9ja)",
        "declared_before_testing": "research/FUTURES_HYPOTHESES.md addendum",
        "translation_table_latest_close": table,
        "points_tests": {},
    }
    for tp_points, sl_points in POINT_BANDS:
        fn, index = make_points_candidates(candles_1h, tp_points, sl_points)
        band = f"tp{tp_points}pts_sl{sl_points}pts"
        report["points_tests"][band] = {}
        for label, cost in COST_SCENARIOS.items():
            result = simulate_futures(
                candles_1h, timeline, index, fn, cost_bps=cost,
                funding=funding, max_positions=2, min_reward_risk=0.5,
                hold_bars=24, bar_ms=3_600_000)
            splits = split_summaries(result["trades"])
            by_symbol = {
                s: summarise([t for t in result["trades"] if t["symbol"] == s])
                for s in symbols
            }
            report["points_tests"][band][label] = {
                "splits": splits, "gate": gate_check(splits),
                "by_symbol": by_symbol, "sim_stats": result["stats"],
            }
            overall = splits["overall"]
            print(f"{band} {label}: trades={overall.get('trades')} "
                  f"win%={overall.get('win_rate_pct')} PF={overall.get('profit_factor')} "
                  f"exp={overall.get('expectancy_r')}R "
                  f"| BTC trades={by_symbol['BTCUSDT'].get('trades')} "
                  f"PF={by_symbol['BTCUSDT'].get('profit_factor')} "
                  f"exp={by_symbol['BTCUSDT'].get('expectancy_r')}R "
                  f"| ETH trades={by_symbol['ETHUSDT'].get('trades')} "
                  f"PF={by_symbol['ETHUSDT'].get('profit_factor')} "
                  f"exp={by_symbol['ETHUSDT'].get('expectancy_r')}R")

    output = ROOT / "research" / "points_results.json"
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
