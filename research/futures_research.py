#!/usr/bin/env python3
"""Ayomide's Bybit crypto signal bot — futures v2 research.

Author: Ayomide Olaniran Timothy (@Ayomide9ja)

Tests the long/short perpetual-futures variants predeclared in
research/FUTURES_HYPOTHESES.md, after Ayomide clarified he wants to catch
directional moves to trade in futures. "Pips" is ambiguous in crypto, so
moves are framed in percentage and R terms, with an explicit target-band
analysis (0.1%-4%) showing which move sizes survive futures costs.

Paper/research only. No credentials, no API keys, no order placement, no
leverage recommendation. Position size comes from stop distance and a
0.5% account-risk budget, never from a leverage multiple.

Costs: 8.5 bps adverse per side base (5.5 bps Bybit taker fee + 3 bps
slippage/spread assumption), sensitivity 5.5/8.5/12/20 bps, plus
historical funding charged/credited at settlements while open where
funding history is available (Binance perp proxy).
"""

from __future__ import annotations

import bisect
import json
import statistics
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "research"))

from bybit_signal_bot import (  # noqa: E402
    BACKTEST_SYMBOLS,
    BAR_MS,
    download_binance_month,
    indicators,
    load_backtest_candles,
    pct_change,
    utc_iso,
)
from v2_research import (  # noqa: E402
    DEV_END_MS,
    funding_at,
    gate_check,
    load_funding,
    prepare,
    split_summaries,
    summarise,
)

FUTURES_COST_LEVELS = [5.5, 8.5, 12, 20]
BASE_COST_BPS = 8.5


# ---------------------------------------------------------------------------
# Direction-aware portfolio simulator with funding
# ---------------------------------------------------------------------------

def simulate_futures(candles_by_symbol, timeline, index_by_symbol, candidate_fn,
                     *, cost_bps=BASE_COST_BPS, funding=None, max_positions=4,
                     max_per_direction=None, min_reward_risk=1.70,
                     hold_bars=24, bar_ms=BAR_MS, starting_equity=10_000.0,
                     risk_pct=0.5):
    cost = cost_bps / 10_000.0
    equity = starting_equity
    positions: list[dict] = []
    pending: list[dict] = []
    cooldown_until: dict[str, int] = {}
    trades: list[dict] = []
    stats = Counter()

    for ts in timeline:
        # Entries at this bar's open.
        still_pending = []
        for cand in pending:
            if cand["entry_ts"] != ts:
                still_pending.append(cand)
                continue
            symbol = cand["symbol"]
            idx = index_by_symbol[symbol].get(ts)
            if idx is None:
                continue
            bar = candles_by_symbol[symbol][idx]
            direction = cand["direction"]
            if direction > 0 and bar.open > cand["max_chase_price"]:
                stats["skipped_gap_chase"] += 1
                continue
            if direction < 0 and bar.open < cand["max_chase_price"]:
                stats["skipped_gap_chase"] += 1
                continue
            if len(positions) >= max_positions or any(
                p["symbol"] == symbol for p in positions
            ):
                stats["skipped_capacity"] += 1
                continue
            if max_per_direction and sum(
                1 for p in positions if p["direction"] == direction
            ) >= max_per_direction:
                stats["skipped_direction_cap"] += 1
                continue
            entry_price = bar.open * (1.0 + direction * cost)
            risk_per_unit = direction * (entry_price - cand["stop_loss"])
            reward = direction * (cand["take_profit"] - entry_price)
            if risk_per_unit <= 0 or reward / risk_per_unit < min_reward_risk:
                stats["skipped_reward_risk"] += 1
                continue
            planned_risk = equity * risk_pct / 100.0
            quantity = planned_risk / risk_per_unit
            if quantity * entry_price > equity * 0.25:
                quantity = equity * 0.25 / entry_price
                planned_risk = quantity * risk_per_unit
            positions.append({
                "symbol": symbol, "direction": direction,
                "signal_ts": cand["signal_ts"], "entry_ts": ts,
                "entry_price": entry_price, "stop_loss": cand["stop_loss"],
                "take_profit": cand["take_profit"], "quantity": quantity,
                "planned_risk": planned_risk, "score": cand.get("score", 0.0),
                "bars_held": 0, "features": cand.get("features", {}),
            })
        pending = still_pending

        # Exits (stop before target when both touched in one bar).
        remaining = []
        for pos in positions:
            idx = index_by_symbol[pos["symbol"]].get(ts)
            if idx is None or ts < pos["entry_ts"]:
                remaining.append(pos)
                continue
            bar = candles_by_symbol[pos["symbol"]][idx]
            pos["bars_held"] += 1
            direction = pos["direction"]
            exit_price = None
            reason = None
            stop_hit = bar.low <= pos["stop_loss"] if direction > 0 \
                else bar.high >= pos["stop_loss"]
            tp_hit = bar.high >= pos["take_profit"] if direction > 0 \
                else bar.low <= pos["take_profit"]
            if stop_hit:
                exit_price = pos["stop_loss"] * (1.0 - direction * cost)
                reason = "stop_loss"
            elif tp_hit:
                exit_price = pos["take_profit"] * (1.0 - direction * cost)
                reason = "take_profit"
            elif pos["bars_held"] >= hold_bars:
                exit_price = bar.close * (1.0 - direction * cost)
                reason = "time_stop"
            if exit_price is None:
                remaining.append(pos)
                continue
            pnl = direction * (exit_price - pos["entry_price"]) * pos["quantity"]
            # Funding settlements while open: longs pay positive funding,
            # shorts pay negative funding. Notional approximated at entry.
            funding_pnl = 0.0
            series = funding.get(pos["symbol"]) if funding else None
            if series:
                times, rates = series
                lo = bisect.bisect_right(times, pos["entry_ts"])
                hi = bisect.bisect_right(times, bar.close_ts)
                notional = pos["quantity"] * pos["entry_price"]
                for rate in rates[lo:hi]:
                    funding_pnl -= direction * rate * notional
            pnl += funding_pnl
            equity += pnl
            trade = {
                "symbol": pos["symbol"],
                "direction": "long" if direction > 0 else "short",
                "signal_ts": pos["signal_ts"], "entry_ts": pos["entry_ts"],
                "exit_ts": bar.close_ts, "entry_time": utc_iso(pos["entry_ts"]),
                "exit_time": utc_iso(bar.close_ts),
                "entry_price": pos["entry_price"], "exit_price": exit_price,
                "score": pos["score"], "bars_held": pos["bars_held"],
                "days_held": round(pos["bars_held"] * bar_ms / 86_400_000, 2),
                "exit_reason": reason, "pnl_usdt": pnl,
                "funding_pnl_usdt": round(funding_pnl, 4),
                "r_multiple": pnl / pos["planned_risk"] if pos["planned_risk"] else 0.0,
            }
            trade.update(pos["features"])
            trades.append(trade)
            cooldown_until[pos["symbol"]] = ts + 12 * bar_ms
        positions = remaining

        # New signals at this bar's close.
        ctx = {"ts": ts, "positions": positions, "pending": pending,
               "cooldown_until": cooldown_until}
        candidates = candidate_fn(ts, ctx)
        stats["signals_generated"] += len(candidates)
        slots = max(0, max_positions - len(positions) - len(pending))
        accepted = candidates[:slots]
        stats["skipped_capacity"] += len(candidates) - len(accepted)
        for cand in accepted:
            cand = dict(cand)
            cand["signal_ts"] = ts + bar_ms
            cand["entry_ts"] = ts + bar_ms
            pending.append(cand)

    return {"trades": trades, "final_equity": equity, "stats": dict(stats),
            "open_at_end": len(positions)}


# ---------------------------------------------------------------------------
# Signal construction (4H long/short)
# ---------------------------------------------------------------------------

class FuturesSignals:
    def __init__(self, candles_by_symbol, prep, funding):
        self.candles = candles_by_symbol
        self.prep = prep
        self.funding = funding
        self.evals = prep["evals"]
        self.index = prep["index_by_symbol"]
        self.ind = prep["ind_by_symbol"]

    def _available(self, symbol, ts, ctx):
        if any(p["symbol"] == symbol for p in ctx["positions"]):
            return False
        if any(c["symbol"] == symbol for c in ctx["pending"]):
            return False
        return ctx["cooldown_until"].get(symbol, 0) <= ts

    def long_candidate(self, ev):
        return {
            "symbol": ev["symbol"], "direction": 1, "score": ev["score"],
            "stop_loss": ev["stop_loss"], "take_profit": ev["take_profit_2"],
            "max_chase_price": ev["max_chase_price"],
            "features": {"breadth_pct": round(self.prep["breadth"].get(
                ev["signal_ts"] - BAR_MS, 0.0), 1)},
        }

    def short_eval(self, symbol, ts):
        """Mirror of the v1 long rules for shorts. Returns candidate or None."""
        ev = self.evals.get((symbol, ts))
        if ev is None:
            return None
        rows = self.candles[symbol]
        idx = self.index[symbol][ts]
        candle = rows[idx]
        btc_ev = self.evals.get(("BTCUSDT", ts))
        if btc_ev is None:
            return None
        btc_down = (btc_ev["close"] < btc_ev["ema50"]
                    and btc_ev["ema20"] < btc_ev["ema50"])
        if not btc_down:
            return None
        ema50_prev = self.ind[symbol].ema50[idx - 6]
        if ema50_prev is None:
            return None
        low_10d = min(c.low for c in rows[idx - 59:idx + 1])
        distance_above_low_pct = pct_change(candle.close, low_10d)
        rs = ev["relative_strength_7d_pp"]
        # Mirrored score.
        score = 0.0
        score += max(0.0, min(-rs, 20.0)) / 20.0 * 35.0
        trend_sep = max(0.0, pct_change(ev["ema50"], ev["ema20"]))
        score += min(trend_sep, 5.0) / 5.0 * 20.0
        score += max(0.0, min(ev["volume_ratio"] - 0.7, 1.3)) / 1.3 * 20.0
        score += max(0.0, 1.0 - abs(distance_above_low_pct) / 5.0) * 15.0
        score += max(0.0, 1.0 - abs(ev["rsi14"] - 40.0) / 20.0) * 10.0

        if not (candle.close < ev["ema20"] < ev["ema50"] and ev["ema50"] < ema50_prev):
            return None
        if symbol == "BTCUSDT":
            if ev["return_7d_pct"] > -3.0:
                return None
        elif rs > -3.0:
            return None
        if ev["return_3d_pct"] >= 0:
            return None
        if not (30.0 <= ev["rsi14"] <= 48.0):
            return None
        if ev["extension_atr"] < -1.2:
            return None
        if distance_above_low_pct > 5.0:
            return None
        if ev["volume_ratio"] < 1.10:
            return None
        if not (0.8 <= ev["atr_pct"] <= 6.0):
            return None
        if score < 50:
            return None
        swing_high = max(c.high for c in rows[idx - 11:idx + 1])
        stop = max(candle.close + 1.25 * ev["atr14"], swing_high + 0.10 * ev["atr14"])
        risk = stop - candle.close
        risk_pct = risk / candle.close * 100.0
        if risk <= 0 or not (1.5 <= risk_pct <= 10.0):
            return None
        return {
            "symbol": symbol, "direction": -1, "score": round(score, 2),
            "stop_loss": stop, "take_profit": candle.close - 2.0 * risk,
            "max_chase_price": candle.close - 0.50 * ev["atr14"],
            "features": {"breadth_pct": round(self.prep["breadth"].get(ts, 0.0), 1)},
        }

    def _funding_ok(self, cand, ts):
        rate = funding_at(self.funding, cand["symbol"], ts + BAR_MS)
        if rate is None:
            return True  # no history: variant reports coverage separately
        if cand["direction"] > 0 and rate > 0.001:
            return False
        if cand["direction"] < 0 and rate < -0.001:
            return False
        return True

    def f1(self, ts, ctx):
        out = []
        for symbol in self.candles:
            if not self._available(symbol, ts, ctx):
                continue
            ev = self.evals.get((symbol, ts))
            if ev and ev["is_signal"] and ev["score"] >= 50:
                cand = self.long_candidate(ev)
                if self._funding_ok(cand, ts):
                    out.append(cand)
                continue
            cand = self.short_eval(symbol, ts)
            if cand and self._funding_ok(cand, ts):
                out.append(cand)
        return sorted(out, key=lambda c: c["score"], reverse=True)

    def f2(self, ts, ctx):
        out = []
        for symbol, rows in self.candles.items():
            if not self._available(symbol, ts, ctx):
                continue
            ev = self.evals.get((symbol, ts))
            if ev is None:
                continue
            idx = self.index[symbol][ts]
            candle = rows[idx]
            prior_high = max(c.high for c in rows[idx - 60:idx])
            prior_low = min(c.low for c in rows[idx - 60:idx])
            atr = ev["atr14"]
            if (candle.close > prior_high and ev["ema20"] > ev["ema50"]
                    and (symbol == "BTCUSDT" or ev["relative_strength_7d_pp"] >= 0)
                    and 55 <= ev["rsi14"] <= 75 and ev["volume_ratio"] >= 1.30
                    and ev["extension_atr"] <= 2.0):
                stop = max(candle.close - 1.50 * atr, prior_high - 0.25 * atr)
                risk = candle.close - stop
                if risk > 0 and 1.5 <= risk / candle.close * 100 <= 10:
                    out.append({
                        "symbol": symbol, "direction": 1, "score": ev["score"],
                        "stop_loss": stop,
                        "take_profit": candle.close + 2.0 * risk,
                        "max_chase_price": candle.close + 0.50 * atr,
                        "features": {},
                    })
            elif (candle.close < prior_low and ev["ema20"] < ev["ema50"]
                    and (symbol == "BTCUSDT" or ev["relative_strength_7d_pp"] <= 0)
                    and 25 <= ev["rsi14"] <= 45 and ev["volume_ratio"] >= 1.30
                    and ev["extension_atr"] >= -2.0):
                stop = min(candle.close + 1.50 * atr, prior_low + 0.25 * atr)
                risk = stop - candle.close
                if risk > 0 and 1.5 <= risk / candle.close * 100 <= 10:
                    out.append({
                        "symbol": symbol, "direction": -1, "score": ev["score"],
                        "stop_loss": stop,
                        "take_profit": candle.close - 2.0 * risk,
                        "max_chase_price": candle.close - 0.50 * atr,
                        "features": {},
                    })
        return sorted(out, key=lambda c: c["score"], reverse=True)

    def f3(self, ts, ctx):
        btc_ev = self.evals.get(("BTCUSDT", ts))
        if btc_ev is None:
            return []
        separation = abs(pct_change(btc_ev["ema20"], btc_ev["ema50"]))
        if separation >= 0.5:
            # Trend regime: F1 sleeve in the regime direction only.
            direction = 1 if btc_ev["ema20"] > btc_ev["ema50"] else -1
            return [c for c in self.f1(ts, ctx) if c["direction"] == direction]
        # Neutral regime: extremes only, both sides.
        out = []
        for symbol, rows in self.candles.items():
            if not self._available(symbol, ts, ctx):
                continue
            ev = self.evals.get((symbol, ts))
            if ev is None or ev["volume_ratio"] < 1.2:
                continue
            idx = self.index[symbol][ts]
            candle = rows[idx]
            atr = ev["atr14"]
            if (ev["rsi14"] < 30 and ev["extension_atr"] <= -1.5
                    and candle.close > candle.open
                    and candle.close > rows[idx - 1].close):
                swing_low = min(c.low for c in rows[idx - 11:idx + 1])
                stop = min(candle.close - 1.25 * atr, swing_low - 0.10 * atr)
                risk = candle.close - stop
                if risk > 0 and 1.5 <= risk / candle.close * 100 <= 10:
                    out.append({
                        "symbol": symbol, "direction": 1, "score": ev["score"],
                        "stop_loss": stop,
                        "take_profit": candle.close + 1.5 * risk,
                        "max_chase_price": candle.close + 0.50 * atr,
                        "features": {"sleeve": "neutral_mean_reversion"},
                    })
            elif (ev["rsi14"] > 70 and ev["extension_atr"] >= 1.5
                    and candle.close < candle.open
                    and candle.close < rows[idx - 1].close):
                swing_high = max(c.high for c in rows[idx - 11:idx + 1])
                stop = max(candle.close + 1.25 * atr, swing_high + 0.10 * atr)
                risk = stop - candle.close
                if risk > 0 and 1.5 <= risk / candle.close * 100 <= 10:
                    out.append({
                        "symbol": symbol, "direction": -1, "score": ev["score"],
                        "stop_loss": stop,
                        "take_profit": candle.close - 1.5 * risk,
                        "max_chase_price": candle.close - 0.50 * atr,
                        "features": {"sleeve": "neutral_mean_reversion"},
                    })
        return sorted(out, key=lambda c: c["score"], reverse=True)


# ---------------------------------------------------------------------------
# F4: 1H small-target intraday pullback (the "pips" test)
# ---------------------------------------------------------------------------

def load_1h_candles(symbols, cache_dir: Path):
    """Binance Vision 1h spot archives as the price proxy, cached locally."""
    import csv as _csv
    import io as _io
    import urllib.error
    import zipfile as _zip
    from bybit_signal_bot import Candle, fetch_bytes, month_range

    cache_dir.mkdir(parents=True, exist_ok=True)
    # Prefetch missing months in parallel.
    from concurrent.futures import ThreadPoolExecutor

    def fetch_month(job):
        symbol, ym = job
        cache_file = cache_dir / f"{symbol}-1h-{ym}.zip"
        if cache_file.exists():
            return
        url = ("https://data.binance.vision/data/spot/monthly/klines/"
               f"{symbol}/1h/{symbol}-1h-{ym}.zip")
        try:
            payload = fetch_bytes(url)
        except Exception:
            return
        cache_file.write_bytes(payload)

    jobs = [(symbol, ym) for symbol in symbols
            for ym in month_range("2023-01", "2026-11")]
    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(fetch_month, jobs))

    grouped = {}
    for symbol in symbols:
        rows = []
        for ym in month_range("2023-01", "2026-11"):
            cache_file = cache_dir / f"{symbol}-1h-{ym}.zip"
            if cache_file.exists():
                payload = cache_file.read_bytes()
            else:
                url = ("https://data.binance.vision/data/spot/monthly/klines/"
                       f"{symbol}/1h/{symbol}-1h-{ym}.zip")
                try:
                    payload = fetch_bytes(url)
                except urllib.error.HTTPError as exc:
                    if exc.code == 404:
                        continue
                    raise
                cache_file.write_bytes(payload)
            with _zip.ZipFile(_io.BytesIO(payload)) as archive:
                text = archive.read(archive.namelist()[0]).decode("utf-8")
            for row in _csv.reader(_io.StringIO(text)):
                if not row or not row[0].isdigit():
                    continue
                ts = int(row[0])
                if ts > 10**15:
                    ts //= 1000
                rows.append(Candle(ts=ts, open=float(row[1]), high=float(row[2]),
                                   low=float(row[3]), close=float(row[4]),
                                   volume=float(row[5]), quote_volume=float(row[7])))
        unique = {c.ts: c for c in rows}
        grouped[symbol] = [unique[ts] for ts in sorted(unique)]
    return grouped


def make_f4(candles_1h, tp_pct, sl_pct):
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

    def f4(ts, ctx):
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
            extension = (candle.close - ema20) / atr
            if abs(extension) > 0.5:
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
                "stop_loss": entry_ref * (1.0 - direction * sl_pct / 100.0),
                "take_profit": entry_ref * (1.0 + direction * tp_pct / 100.0),
                "max_chase_price": entry_ref + direction * 0.25 * atr,
                "features": {"tp_pct": tp_pct, "sl_pct": sl_pct},
            })
        return out

    return f4, index


# ---------------------------------------------------------------------------
# Target-band analysis on F1 entries
# ---------------------------------------------------------------------------

def target_band_analysis(trades, candles_by_symbol, index_by_symbol):
    bands = [0.1, 0.25, 0.5, 1.0, 2.0, 4.0]
    horizons = {"24h": 6, "4d": 24}
    result = {}
    for label, bars in horizons.items():
        mfe, mae = [], []
        hit = {b: 0 for b in bands}
        hit_before_adverse = {(b, a): 0 for b in bands for a in (0.5, 1.0)}
        counted = 0
        for trade in trades:
            symbol = trade["symbol"]
            direction = 1 if trade["direction"] == "long" else -1
            idx = index_by_symbol[symbol].get(trade["entry_ts"])
            if idx is None:
                continue
            entry = trade["entry_price"]
            window = candles_by_symbol[symbol][idx:idx + bars]
            if not window:
                continue
            counted += 1
            fav = max(direction * (c.high if direction > 0 else c.low) / entry
                      for c in window)
            adv = min(direction * (c.low if direction > 0 else c.high) / entry
                      for c in window)
            # direction*(price/entry): for shorts this flips sign correctly
            # only via the transforms below.
            if direction > 0:
                mfe_pct = (max(c.high for c in window) / entry - 1) * 100
                mae_pct = (min(c.low for c in window) / entry - 1) * 100
            else:
                mfe_pct = (1 - min(c.low for c in window) / entry) * 100
                mae_pct = (1 - max(c.high for c in window) / entry) * 100
            mfe.append(mfe_pct)
            mae.append(mae_pct)
            for band in bands:
                if mfe_pct >= band:
                    hit[band] += 1
                for adverse in (0.5, 1.0):
                    outcome = None
                    for c in window:
                        if direction > 0:
                            fav_hit = (c.high / entry - 1) * 100 >= band
                            adv_hit = (c.low / entry - 1) * 100 <= -adverse
                        else:
                            fav_hit = (1 - c.low / entry) * 100 >= band
                            adv_hit = (1 - c.high / entry) * 100 <= -adverse
                        if adv_hit:  # pessimistic: adverse first in same bar
                            outcome = False
                            break
                        if fav_hit:
                            outcome = True
                            break
                    if outcome:
                        hit_before_adverse[(band, adverse)] += 1
        result[label] = {
            "entries": counted,
            "median_mfe_pct": round(statistics.median(mfe), 3) if mfe else None,
            "median_mae_pct": round(statistics.median(mae), 3) if mae else None,
            "hit_rate_pct": {f"+{b}%": round(hit[b] / counted * 100, 1)
                             for b in bands} if counted else {},
            "hit_before_adverse_pct": {
                f"+{b}% before -{a}%": round(
                    hit_before_adverse[(b, a)] / counted * 100, 1)
                for b in bands for a in (0.5, 1.0)} if counted else {},
        }
    return result


# ---------------------------------------------------------------------------

def run_futures_variant(name, candidate_fn, candles, timeline, index, funding,
                        **sim_kwargs):
    base = simulate_futures(candles, timeline, index, candidate_fn,
                            cost_bps=BASE_COST_BPS, funding=funding, **sim_kwargs)
    splits = split_summaries(base["trades"])
    sensitivity = {}
    for cost in FUTURES_COST_LEVELS:
        result = simulate_futures(candles, timeline, index, candidate_fn,
                                  cost_bps=cost, funding=funding, **sim_kwargs)
        s = summarise(result["trades"])
        sensitivity[f"{cost}bps"] = {"trades": s.get("trades", 0),
                                     "pf": s.get("profit_factor"),
                                     "expectancy_r": s.get("expectancy_r")}
    by_direction = {
        d: summarise([t for t in base["trades"] if t["direction"] == d])
        for d in ("long", "short")
    }
    report = {"splits": splits, "gate": gate_check(splits),
              "cost_sensitivity": sensitivity, "by_direction": by_direction,
              "sim_stats": base["stats"], "open_at_end": base["open_at_end"],
              "total_funding_pnl_usdt": round(
                  sum(t["funding_pnl_usdt"] for t in base["trades"]), 2)}
    overall, val = splits["overall"], splits["validation_2025_2026"]
    print(f"{name}: trades={overall.get('trades')} win%={overall.get('win_rate_pct')} "
          f"PF={overall.get('profit_factor')} exp={overall.get('expectancy_r')}R "
          f"total={overall.get('total_r')}R DD={overall.get('max_drawdown_realised_equity_pct')}% "
          f"| val trades={val.get('trades')} PF={val.get('profit_factor')} "
          f"exp={val.get('expectancy_r')}R | gate={'PASS' if report['gate']['pass'] else 'FAIL'} "
          f"{[k for k, v in report['gate']['checks'].items() if not v]}")
    print(f"  long={by_direction['long'].get('trades')} PF={by_direction['long'].get('profit_factor')} "
          f"exp={by_direction['long'].get('expectancy_r')}R | "
          f"short={by_direction['short'].get('trades')} PF={by_direction['short'].get('profit_factor')} "
          f"exp={by_direction['short'].get('expectancy_r')}R | "
          f"funding_pnl=${report['total_funding_pnl_usdt']}")
    return report, base["trades"]


def main() -> int:
    candles = load_backtest_candles(
        BACKTEST_SYMBOLS, "2023-01", "2026-11", ROOT / "data" / "cache")
    prep = prepare(candles)
    funding = load_funding(BACKTEST_SYMBOLS, ROOT / "data" / "cache" / "funding")
    funding_available = [s for s, v in funding.items() if v]
    print(f"Funding history: {len(funding_available)}/{len(BACKTEST_SYMBOLS)} symbols")

    signals = FuturesSignals(candles, prep, funding)
    timeline, index = prep["timeline"], prep["index_by_symbol"]

    report = {
        "author": "Ayomide Olaniran Timothy (@Ayomide9ja)",
        "declared_before_testing": "research/FUTURES_HYPOTHESES.md",
        "data": "Binance Vision spot 4H proxy (1H for F4), fixed 24-pair universe, Jan 2023-Nov 2026",
        "base_costs_bps_each_side": BASE_COST_BPS,
        "funding_history_symbols_available": funding_available,
        "variants": {},
    }

    f1_report, f1_trades = run_futures_variant(
        "f1_symmetric_trend_ls", signals.f1, candles, timeline, index, funding,
        max_positions=4, max_per_direction=2)
    report["variants"]["f1_symmetric_trend_ls"] = f1_report
    report["target_band_analysis_f1_entries"] = target_band_analysis(
        f1_trades, candles, index)
    print(json.dumps(report["target_band_analysis_f1_entries"], indent=2))

    for name, fn, kwargs in [
        ("f2_donchian_breakout_breakdown", signals.f2, {"max_positions": 4}),
        ("f3_regime_adaptive", signals.f3, {"max_positions": 4, "min_reward_risk": 1.30}),
    ]:
        variant_report, _ = run_futures_variant(
            name, fn, candles, timeline, index, funding, **kwargs)
        report["variants"][name] = variant_report

    # F4 small-target intraday on 1H.
    symbols_1h = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT"]
    candles_1h = load_1h_candles(symbols_1h, ROOT / "data" / "cache" / "1h")
    timeline_1h = sorted({c.ts for rows in candles_1h.values() for c in rows})
    for name, tp_pct, sl_pct in [("f4a_intraday_tp0.5_sl0.5", 0.5, 0.5),
                                 ("f4b_intraday_tp1.0_sl0.5", 1.0, 0.5)]:
        fn, index_1h = make_f4(candles_1h, tp_pct, sl_pct)
        variant_report, _ = run_futures_variant(
            name, fn, candles_1h, timeline_1h, index_1h, funding,
            max_positions=2, min_reward_risk=0.5, hold_bars=24,
            bar_ms=3_600_000)
        report["variants"][name] = variant_report

    output = ROOT / "research" / "futures_results.json"
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
