#!/usr/bin/env python3
"""Ayomide's Bybit crypto signal bot — v2 research pass.

Author: Ayomide Olaniran Timothy (@Ayomide9ja)

Tests the variants predeclared in research/V2_HYPOTHESES.md (written before
any v2 test was run) plus a quantified audit of why v1.1 is weak.

Discipline:
- Spot, long-only, 1-4 day horizon, same fixed 24-pair universe and
  Binance Vision 4H proxy data as v1, Jan 2023-Nov 2026.
- Base costs 15 bps adverse each side; sensitivity at 0/10/15/25 bps.
- Development 2023-2024, validation 2025-2026, year-by-year for every
  variant. Validation years were already seen in v1 work, so they are a
  discipline check, not a pristine holdout.
- Every predeclared variant is reported, including failures. Nothing is
  re-tuned after seeing results.
- Promotion gate: PF >= 1.25, expectancy >= +0.10R, >= 100 trades,
  validation positive, max realised DD < 15% after costs. Passing would
  still mean paper-only forward testing.

No API keys, no order placement. Public historical data only.
"""

from __future__ import annotations

import bisect
import csv
import io
import json
import math
import statistics
import sys
import urllib.error
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bybit_signal_bot import (  # noqa: E402
    BACKTEST_SYMBOLS,
    BAR_MS,
    evaluate_signal,
    fetch_bytes,
    indicators,
    load_backtest_candles,
    utc_iso,
)

DEV_END_MS = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
COST_LEVELS = [0, 10, 15, 25]


# ---------------------------------------------------------------------------
# Data preparation: evaluations, breadth, funding
# ---------------------------------------------------------------------------

def prepare(candles_by_symbol):
    """Precompute v1 evaluations and market breadth for every bar.

    Cached to data/cache/evals_cache.pkl (excluded from GitHub) because
    evaluating 24 symbols x ~8,600 bars is the slow step; the cache is
    keyed by universe size and last BTC timestamp.
    """
    import pickle

    cache_file = ROOT / "data" / "cache" / "evals_cache.pkl"
    cache_key = (tuple(sorted(candles_by_symbol)),
                 candles_by_symbol["BTCUSDT"][-1].ts,
                 len(candles_by_symbol["BTCUSDT"]))
    if cache_file.exists():
        try:
            with cache_file.open("rb") as fh:
                cached = pickle.load(fh)
            if cached.get("key") == cache_key:
                return cached["prep"]
        except Exception:
            pass
    prep = _prepare_uncached(candles_by_symbol)
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        with cache_file.open("wb") as fh:
            pickle.dump({"key": cache_key, "prep": prep}, fh)
    except Exception:
        pass
    return prep


def _prepare_uncached(candles_by_symbol):
    btc = candles_by_symbol["BTCUSDT"]
    btc_ind = indicators(btc)
    btc_index = {c.ts: i for i, c in enumerate(btc)}
    ind_by_symbol = {s: indicators(rows) for s, rows in candles_by_symbol.items()}
    index_by_symbol = {
        s: {c.ts: i for i, c in enumerate(rows)}
        for s, rows in candles_by_symbol.items()
    }
    timeline = sorted({c.ts for rows in candles_by_symbol.values() for c in rows})

    evals: dict[tuple[str, int], dict] = {}
    breadth: dict[int, float] = {}
    for ts in timeline:
        above = 0
        counted = 0
        for symbol, rows in candles_by_symbol.items():
            idx = index_by_symbol[symbol].get(ts)
            if idx is None or idx < 70:
                continue
            ema50 = ind_by_symbol[symbol].ema50[idx]
            if ema50 is not None:
                counted += 1
                if rows[idx].close > ema50:
                    above += 1
            ev = evaluate_signal(
                symbol, rows, ind_by_symbol[symbol], idx, btc, btc_ind, btc_index,
                min_score=0.0,
            )
            if "close" in ev:
                evals[(symbol, ts)] = ev
        breadth[ts] = (above / counted * 100.0) if counted else 0.0
    return {
        "timeline": timeline,
        "index_by_symbol": index_by_symbol,
        "ind_by_symbol": ind_by_symbol,
        "evals": evals,
        "breadth": breadth,
    }


def load_funding(symbols, cache_dir: Path):
    """Historical perp funding from Binance Vision futures archives.

    Returns {symbol: (sorted calc_times_ms, rates)} or None per symbol when
    the archive is unavailable. Cached under data/cache/funding/ (excluded
    from GitHub like all cached market data).
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    months = []
    year, month = 2023, 1
    while (year, month) <= (2026, 11):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    # Prefetch missing months in parallel; 404s get a .missing marker so
    # repeat runs do not re-request unlisted months.
    from concurrent.futures import ThreadPoolExecutor

    def fetch_month(job):
        symbol, ym = job
        cache_file = cache_dir / f"{symbol}-fundingRate-{ym}.zip"
        marker = cache_dir / f"{symbol}-fundingRate-{ym}.missing"
        if cache_file.exists() or marker.exists():
            return
        url = (
            "https://data.binance.vision/data/futures/um/monthly/"
            f"fundingRate/{symbol}/{symbol}-fundingRate-{ym}.zip"
        )
        try:
            payload = fetch_bytes(url)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                marker.write_text("404\n", encoding="utf-8")
            return
        except Exception:
            return
        cache_file.write_bytes(payload)

    jobs = [(symbol, ym) for symbol in symbols for ym in months]
    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(fetch_month, jobs))

    out = {}
    for symbol in symbols:
        times: list[int] = []
        rates: list[float] = []
        ok = True
        for ym in months:
            cache_file = cache_dir / f"{symbol}-fundingRate-{ym}.zip"
            if not cache_file.exists():
                continue  # perp not listed yet that month / unavailable
            payload = cache_file.read_bytes()
            try:
                with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                    text = archive.read(archive.namelist()[0]).decode("utf-8")
            except Exception:
                ok = False
                break
            for row in csv.reader(io.StringIO(text)):
                if len(row) < 3 or not row[0].strip().isdigit():
                    continue
                ts = int(row[0])
                if ts > 10**15:
                    ts //= 1000
                try:
                    rate = float(row[2])
                except ValueError:
                    continue
                times.append(ts)
                rates.append(rate)
        if ok and times:
            paired = sorted(zip(times, rates))
            out[symbol] = ([p[0] for p in paired], [p[1] for p in paired])
        else:
            out[symbol] = None
    return out


def funding_at(funding, symbol, ts_ms):
    series = funding.get(symbol) if funding else None
    if not series:
        return None
    times, rates = series
    pos = bisect.bisect_right(times, ts_ms) - 1
    return rates[pos] if pos >= 0 else None


# ---------------------------------------------------------------------------
# Portfolio simulator (market / limit entry, fixed / trailing exit)
# ---------------------------------------------------------------------------

def simulate(candles_by_symbol, prep, candidate_fn, *, cost_bps=15.0,
             entry_cost_bps=None, max_positions=4, max_entries_per_day=None,
             starting_equity=10_000.0, risk_pct=0.5, candidates_by_ts=None,
             min_reward_risk=1.70):
    """candidate_fn(ts, evals_at_ts, ctx) -> list of candidate dicts.

    Candidate fields: symbol, score, stop_loss, take_profit_2 (or None for
    trailing), atr14, entry_mode ('market'|'limit'), limit_price,
    max_chase_price, features (dict copied onto the trade record).
    """
    if entry_cost_bps is None:
        entry_cost_bps = cost_bps
    entry_cost = entry_cost_bps / 10_000.0
    exit_cost = cost_bps / 10_000.0
    timeline = prep["timeline"]
    index_by_symbol = prep["index_by_symbol"]
    evals = prep["evals"]

    equity = starting_equity
    positions: list[dict] = []
    pending: list[dict] = []  # market: entry_ts; limit: expires_ts
    cooldown_until: dict[str, int] = {}
    trades: list[dict] = []
    entries_by_day: Counter = Counter()
    stats = Counter()

    def open_position(cand, ts, raw_entry_price):
        nonlocal equity
        entry_price = raw_entry_price * (1.0 + entry_cost)
        risk_per_unit = entry_price - cand["stop_loss"]
        if risk_per_unit <= 0:
            stats["skipped_bad_risk"] += 1
            return False
        tp = cand.get("take_profit_2")
        if tp is not None and (tp - entry_price) / risk_per_unit < min_reward_risk:
            stats["skipped_reward_risk"] += 1
            return False
        planned_risk = equity * risk_pct / 100.0
        quantity = planned_risk / risk_per_unit
        if quantity * entry_price > equity * 0.25:
            quantity = equity * 0.25 / entry_price
            planned_risk = quantity * risk_per_unit
        positions.append({
            "symbol": cand["symbol"],
            "signal_ts": cand["signal_ts"],
            "entry_ts": ts,
            "entry_price": entry_price,
            "stop_loss": cand["stop_loss"],
            "initial_stop": cand["stop_loss"],
            "take_profit": tp,
            "trailing": tp is None,
            "atr": cand["atr14"],
            "highest_close": raw_entry_price,
            "quantity": quantity,
            "planned_risk": planned_risk,
            "score": cand.get("score", 0.0),
            "bars_held": 0,
            "concurrent_at_entry": len(positions) + 1,
            "features": cand.get("features", {}),
        })
        entries_by_day[datetime.fromtimestamp(ts / 1000, tz=timezone.utc).date()] += 1
        return True

    for ts in timeline:
        day = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).date()

        # 1) Entries: market orders at this bar's open; limit orders if the
        #    bar trades through the limit.
        still_pending = []
        for cand in pending:
            symbol = cand["symbol"]
            idx = index_by_symbol[symbol].get(ts)
            if idx is None:
                if cand["entry_mode"] == "limit" and ts <= cand["expires_ts"]:
                    still_pending.append(cand)
                continue
            bar = candles_by_symbol[symbol][idx]
            if cand["entry_mode"] == "market":
                if cand["entry_ts"] != ts:
                    still_pending.append(cand)
                    continue
                if bar.open > cand["max_chase_price"]:
                    stats["skipped_gap_chase"] += 1
                    continue
                if len(positions) >= max_positions or any(
                    p["symbol"] == symbol for p in positions
                ):
                    stats["skipped_capacity"] += 1
                    continue
                if max_entries_per_day and entries_by_day[day] >= max_entries_per_day:
                    stats["skipped_daily_cap"] += 1
                    continue
                open_position(cand, ts, bar.open)
            else:  # limit
                if ts > cand["expires_ts"]:
                    stats["limit_unfilled_expired"] += 1
                    continue
                if bar.low <= cand["limit_price"]:
                    if len(positions) >= max_positions or any(
                        p["symbol"] == symbol for p in positions
                    ):
                        stats["skipped_capacity"] += 1
                        continue
                    if max_entries_per_day and entries_by_day[day] >= max_entries_per_day:
                        stats["skipped_daily_cap"] += 1
                        continue
                    stats["limit_filled"] += 1
                    open_position(cand, ts, min(cand["limit_price"], bar.open))
                else:
                    still_pending.append(cand)
        pending = still_pending

        # 2) Exits on this bar (stop before target when both touched).
        remaining = []
        for pos in positions:
            idx = index_by_symbol[pos["symbol"]].get(ts)
            if idx is None or ts < pos["entry_ts"]:
                remaining.append(pos)
                continue
            bar = candles_by_symbol[pos["symbol"]][idx]
            pos["bars_held"] += 1
            exit_price = None
            reason = None
            if bar.low <= pos["stop_loss"]:
                exit_price = pos["stop_loss"] * (1.0 - exit_cost)
                reason = "trailing_stop" if (
                    pos["trailing"] and pos["stop_loss"] > pos["initial_stop"]
                ) else "stop_loss"
            elif pos["take_profit"] is not None and bar.high >= pos["take_profit"]:
                exit_price = pos["take_profit"] * (1.0 - exit_cost)
                reason = "take_profit_2r"
            elif pos["bars_held"] >= 24:
                exit_price = bar.close * (1.0 - exit_cost)
                reason = "time_stop_4d"
            if exit_price is None:
                if pos["trailing"]:
                    pos["highest_close"] = max(pos["highest_close"], bar.close)
                    trail = pos["highest_close"] - 2.0 * pos["atr"]
                    pos["stop_loss"] = max(pos["stop_loss"], trail)
                remaining.append(pos)
                continue
            pnl = (exit_price - pos["entry_price"]) * pos["quantity"]
            equity += pnl
            trade = {
                "symbol": pos["symbol"],
                "signal_ts": pos["signal_ts"],
                "entry_ts": pos["entry_ts"],
                "exit_ts": bar.close_ts,
                "entry_time": utc_iso(pos["entry_ts"]),
                "exit_time": utc_iso(bar.close_ts),
                "entry_price": pos["entry_price"],
                "exit_price": exit_price,
                "score": pos["score"],
                "bars_held": pos["bars_held"],
                "days_held": round(pos["bars_held"] / 6.0, 2),
                "exit_reason": reason,
                "pnl_usdt": pnl,
                "r_multiple": pnl / pos["planned_risk"] if pos["planned_risk"] else 0.0,
                "concurrent_at_entry": pos["concurrent_at_entry"],
            }
            trade.update(pos["features"])
            trades.append(trade)
            cooldown_until[pos["symbol"]] = ts + 12 * BAR_MS
        positions = remaining

        # 3) New signals at this bar's close.
        if candidates_by_ts is not None:
            candidates = [
                c for c in candidates_by_ts.get(ts, [])
                if not any(p["symbol"] == c["symbol"] for p in positions)
                and not any(p["symbol"] == c["symbol"] for p in pending)
                and cooldown_until.get(c["symbol"], 0) <= ts
            ]
            stats["signals_generated"] += len(candidates)
            slots = max(0, max_positions - len(positions) - len(pending))
            accepted = candidates[:slots]
            stats["skipped_capacity"] += len(candidates) - len(accepted)
            for cand in accepted:
                cand = dict(cand)
                cand["signal_ts"] = ts + BAR_MS
                if cand["entry_mode"] == "market":
                    cand["entry_ts"] = ts + BAR_MS
                else:
                    cand["expires_ts"] = ts + 6 * BAR_MS
                pending.append(cand)
            continue
        evals_at_ts = {}
        for symbol in candles_by_symbol:
            ev = evals.get((symbol, ts))
            if ev is None:
                continue
            if any(p["symbol"] == symbol for p in positions):
                continue
            if any(c["symbol"] == symbol for c in pending):
                continue
            if cooldown_until.get(symbol, 0) > ts:
                continue
            evals_at_ts[symbol] = ev
        ctx = {
            "breadth": prep["breadth"].get(ts, 0.0),
            "candles_by_symbol": candles_by_symbol,
            "index_by_symbol": index_by_symbol,
            "ts": ts,
        }
        candidates = candidate_fn(ts, evals_at_ts, ctx)
        stats["signals_generated"] += len(candidates)
        slots = max(0, max_positions - len(positions) - len(pending))
        accepted = candidates[:slots]
        stats["skipped_capacity"] += len(candidates) - len(accepted)
        for cand in accepted:
            cand = dict(cand)
            cand["signal_ts"] = ts + BAR_MS
            if cand["entry_mode"] == "market":
                cand["entry_ts"] = ts + BAR_MS
            else:
                cand["expires_ts"] = ts + 6 * BAR_MS
            pending.append(cand)

    return {"trades": trades, "final_equity": equity, "stats": dict(stats),
            "open_at_end": len(positions)}


def summarise(trades, starting_equity=10_000.0):
    if not trades:
        return {"trades": 0}
    wins = [t for t in trades if t["pnl_usdt"] > 0]
    losses = [t for t in trades if t["pnl_usdt"] <= 0]
    gross_profit = sum(t["pnl_usdt"] for t in wins)
    gross_loss = abs(sum(t["pnl_usdt"] for t in losses))
    equity = peak = starting_equity
    max_dd = 0.0
    for trade in sorted(trades, key=lambda x: x["exit_ts"]):
        equity += trade["pnl_usdt"]
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak * 100.0)
    r_values = [t["r_multiple"] for t in trades]
    expectancy = statistics.mean(r_values)
    t_stat = None
    if len(r_values) > 2 and statistics.pstdev(r_values) > 0:
        t_stat = expectancy / (statistics.stdev(r_values) / math.sqrt(len(r_values)))
    return {
        "trades": len(trades),
        "win_rate_pct": round(len(wins) / len(trades) * 100.0, 2),
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else None,
        "expectancy_r": round(expectancy, 4),
        "t_stat": round(t_stat, 2) if t_stat is not None else None,
        "total_r": round(sum(r_values), 2),
        "return_on_starting_equity_pct": round(
            sum(t["pnl_usdt"] for t in trades) / starting_equity * 100.0, 2),
        "max_drawdown_realised_equity_pct": round(max_dd, 2),
        "average_days_held": round(statistics.mean(t["days_held"] for t in trades), 2),
        "exit_reasons": dict(Counter(t["exit_reason"] for t in trades)),
    }


def split_summaries(trades):
    dev = [t for t in trades if t["entry_ts"] < DEV_END_MS]
    val = [t for t in trades if t["entry_ts"] >= DEV_END_MS]
    by_year = {}
    for year in (2023, 2024, 2025, 2026):
        rows = [t for t in trades
                if datetime.fromtimestamp(t["entry_ts"] / 1000, tz=timezone.utc).year == year]
        by_year[str(year)] = summarise(rows)
    return {
        "overall": summarise(trades),
        "development_2023_2024": summarise(dev),
        "validation_2025_2026": summarise(val),
        "by_year": by_year,
    }


def gate_check(splits):
    overall = splits["overall"]
    val = splits["validation_2025_2026"]
    checks = {
        "trades>=100": overall.get("trades", 0) >= 100,
        "pf>=1.25": (overall.get("profit_factor") or 0) >= 1.25,
        "expectancy>=+0.10R": (overall.get("expectancy_r") or -9) >= 0.10,
        "validation_positive": (val.get("expectancy_r") or -9) > 0
        and (val.get("profit_factor") or 0) > 1.0,
        "max_dd<15%": (overall.get("max_drawdown_realised_equity_pct") or 99) < 15,
    }
    return {"pass": all(checks.values()), "checks": checks}


# ---------------------------------------------------------------------------
# Candidate builders (the predeclared variants)
# ---------------------------------------------------------------------------

def features_of(ev, breadth):
    return {
        "breadth_pct": round(breadth, 1),
        "relative_strength_7d_pp": ev["relative_strength_7d_pp"],
        "btc_return_7d_pct": ev["btc_return_7d_pct"],
        "volume_ratio": ev["volume_ratio"],
        "extension_atr": ev["extension_atr"],
        "rsi14": ev["rsi14"],
        "atr_pct": ev["atr_pct"],
    }


def market_candidate(ev, breadth, take_profit=True):
    return {
        "symbol": ev["symbol"],
        "score": ev["score"],
        "stop_loss": ev["stop_loss"],
        "take_profit_2": ev["take_profit_2"] if take_profit else None,
        "atr14": ev["atr14"],
        "entry_mode": "market",
        "max_chase_price": ev["max_chase_price"],
        "features": features_of(ev, breadth),
    }


def v1_candidates(ts, evals_at_ts, ctx):
    out = [market_candidate(ev, ctx["breadth"])
           for ev in evals_at_ts.values()
           if ev["is_signal"] and ev["score"] >= 50]
    return sorted(out, key=lambda c: c["score"], reverse=True)


def v2a_candidates(ts, evals_at_ts, ctx):
    if ctx["breadth"] < 60:
        return []
    out = [market_candidate(ev, ctx["breadth"])
           for ev in evals_at_ts.values()
           if ev["is_signal"] and ev["score"] >= 50 and ev["btc_return_7d_pct"] > 0]
    return sorted(out, key=lambda c: c["score"], reverse=True)


def v2b_candidates(ts, evals_at_ts, ctx):
    ranked = []
    for ev in evals_at_ts.values():
        if not ev["btc_regime_ok"]:
            continue
        if not (ev["close"] > ev["ema20"] > ev["ema50"]):
            continue
        if not (52 <= ev["rsi14"] <= 70):
            continue
        if ev["extension_atr"] > 1.2:
            continue
        if ev["volume_ratio"] < 1.0:
            continue
        if not (0.8 <= ev["atr_pct"] <= 6.0):
            continue
        if ev["symbol"] == "BTCUSDT":
            if ev["return_7d_pct"] < 3:
                continue
            rs = ev["return_7d_pct"]
        else:
            if ev["relative_strength_7d_pp"] < 3:
                continue
            rs = ev["relative_strength_7d_pp"]
        if not (1.5 <= ev["risk_pct"] <= 10):
            continue
        rank_metric = rs / ev["atr_pct"] if ev["atr_pct"] else 0.0
        cand = market_candidate(ev, ctx["breadth"])
        cand["score"] = rank_metric
        cand["features"]["rank_metric_rs_per_atr_pct"] = round(rank_metric, 3)
        ranked.append(cand)
    ranked.sort(key=lambda c: c["score"], reverse=True)
    return ranked[:3]


def v2c_candidates(ts, evals_at_ts, ctx):
    out = []
    for ev in evals_at_ts.values():
        if not (ev["is_signal"] and ev["score"] >= 50):
            continue
        limit_price = ev["close"] - 0.5 * ev["atr14"]
        risk = limit_price - ev["stop_loss"]
        if risk <= 0:
            continue
        out.append({
            "symbol": ev["symbol"],
            "score": ev["score"],
            "stop_loss": ev["stop_loss"],
            "take_profit_2": limit_price + 2.0 * risk,
            "atr14": ev["atr14"],
            "entry_mode": "limit",
            "limit_price": limit_price,
            "features": features_of(ev, ctx["breadth"]),
        })
    return sorted(out, key=lambda c: c["score"], reverse=True)


def v2d_candidates(ts, evals_at_ts, ctx):
    out = [market_candidate(ev, ctx["breadth"], take_profit=False)
           for ev in evals_at_ts.values()
           if ev["is_signal"] and ev["score"] >= 50]
    return sorted(out, key=lambda c: c["score"], reverse=True)


def v2e_candidates(ts, evals_at_ts, ctx):
    out = []
    for ev in evals_at_ts.values():
        if ev["btc_regime_ok"]:
            if ev["is_signal"] and ev["score"] >= 50:
                cand = market_candidate(ev, ctx["breadth"])
                cand["features"]["sleeve"] = "momentum"
                out.append(cand)
            continue
        # Oversold bounce sleeve (BTC regime not up).
        symbol = ev["symbol"]
        rows = ctx["candles_by_symbol"][symbol]
        idx = ctx["index_by_symbol"][symbol][ts]
        candle = rows[idx]
        if not (ev["ema20"] > ev["ema50"]):
            continue
        if ev["rsi14"] >= 35:
            continue
        if ev["extension_atr"] > -1.5:
            continue
        if not (candle.close > candle.open and candle.close > rows[idx - 1].close):
            continue
        if ev["volume_ratio"] < 1.2:
            continue
        swing_low = min(c.low for c in rows[idx - 11:idx + 1])
        stop = min(candle.close - 1.25 * ev["atr14"], swing_low - 0.10 * ev["atr14"])
        risk = candle.close - stop
        risk_pct = risk / candle.close * 100.0
        if risk <= 0 or not (1.5 <= risk_pct <= 10):
            continue
        cand = market_candidate(ev, ctx["breadth"])
        cand["stop_loss"] = stop
        cand["take_profit_2"] = candle.close + 1.5 * risk
        cand["features"]["sleeve"] = "oversold_bounce"
        out.append(cand)
    return sorted(out, key=lambda c: c["score"], reverse=True)


def make_v2g_candidates(funding):
    def v2g_candidates(ts, evals_at_ts, ctx):
        if ctx["breadth"] < 60:
            return []
        out = []
        for ev in evals_at_ts.values():
            if not (ev["is_signal"] and ev["score"] >= 50):
                continue
            rate = funding_at(funding, ev["symbol"], ts + BAR_MS)
            if rate is None or rate > 0.001:
                continue
            cand = market_candidate(ev, ctx["breadth"])
            cand["features"]["funding_rate_pct"] = round(rate * 100, 5)
            out.append(cand)
        return sorted(out, key=lambda c: c["score"], reverse=True)
    return v2g_candidates


# ---------------------------------------------------------------------------
# v1 audit
# ---------------------------------------------------------------------------

def bucket_stats(trades, key, buckets):
    out = {}
    for label, lo, hi in buckets:
        rows = [t for t in trades if lo <= t.get(key, -999) < hi]
        if rows:
            s = summarise(rows)
            out[label] = {"trades": s["trades"], "pf": s["profit_factor"],
                          "expectancy_r": s["expectancy_r"]}
    return out


def audit_v1(trades, zero_cost_trades, stats):
    by_symbol = Counter(t["symbol"] for t in trades)
    entry_days = Counter(
        datetime.fromtimestamp(t["entry_ts"] / 1000, tz=timezone.utc).date()
        for t in trades)
    overlap_days = sum(1 for _, n in entry_days.items() if n >= 2)
    return {
        "signals_generated": stats.get("signals_generated"),
        "skipped_gap_chase": stats.get("skipped_gap_chase"),
        "skipped_capacity": stats.get("skipped_capacity"),
        "trades_per_month": round(len(trades) / 47.0, 2),
        "exit_mix": dict(Counter(t["exit_reason"] for t in trades)),
        "expectancy_by_exit": {
            reason: round(statistics.mean(
                [t["r_multiple"] for t in trades if t["exit_reason"] == reason]), 3)
            for reason in sorted({t["exit_reason"] for t in trades})
        },
        "cost_drag_expectancy_r": {
            "zero_cost": summarise(zero_cost_trades)["expectancy_r"],
            "15bps_each_side": summarise(trades)["expectancy_r"],
        },
        "score_buckets": bucket_stats(
            trades, "score", [("50-60", 50, 60), ("60-70", 60, 70), ("70+", 70, 999)]),
        "breadth_buckets": bucket_stats(
            trades, "breadth_pct",
            [("<40%", 0, 40), ("40-60%", 40, 60), ("60-80%", 60, 80), ("80%+", 80, 101)]),
        "btc_7d_buckets": bucket_stats(
            trades, "btc_return_7d_pct",
            [("<=0%", -999, 0), ("0-5%", 0, 5), ("5%+", 5, 999)]),
        "concurrent_at_entry": dict(Counter(t["concurrent_at_entry"] for t in trades)),
        "expectancy_by_concurrency": {
            str(n): round(statistics.mean(
                [t["r_multiple"] for t in trades if t["concurrent_at_entry"] == n]), 3)
            for n in sorted({t["concurrent_at_entry"] for t in trades})
        },
        "days_with_multiple_entries": overlap_days,
        "top_symbols": by_symbol.most_common(8),
        "distinct_symbols_traded": len(by_symbol),
    }


# ---------------------------------------------------------------------------

def precompute_candidates(candidate_fn, candles, prep):
    """Evaluate candidates once per bar; the simulator filters availability.

    Note: ranking variants truncate to their top candidates before the
    availability filter, so a held/cooldown symbol can consume a rank slot.
    That is conservative (fewer trades), never look-ahead.
    """
    out = {}
    for ts in prep["timeline"]:
        evals_at_ts = {}
        for symbol in candles:
            ev = prep["evals"].get((symbol, ts))
            if ev is not None:
                evals_at_ts[symbol] = ev
        ctx = {"breadth": prep["breadth"].get(ts, 0.0),
               "candles_by_symbol": candles,
               "index_by_symbol": prep["index_by_symbol"], "ts": ts}
        candidates = candidate_fn(ts, evals_at_ts, ctx)
        if candidates:
            out[ts] = candidates
    return out


def run_variant(name, candidate_fn, candles, prep, **sim_kwargs):
    entry_cost_fn = sim_kwargs.pop("entry_cost_fn", None)
    candidates_by_ts = precompute_candidates(candidate_fn, candles, prep)
    base = simulate(candles, prep, candidate_fn, cost_bps=15,
                    entry_cost_bps=entry_cost_fn(15) if entry_cost_fn else None,
                    candidates_by_ts=candidates_by_ts, **sim_kwargs)
    splits = split_summaries(base["trades"])
    sensitivity = {}
    for cost in COST_LEVELS:
        result = simulate(candles, prep, candidate_fn, cost_bps=cost,
                          entry_cost_bps=entry_cost_fn(cost) if entry_cost_fn else None,
                          candidates_by_ts=candidates_by_ts, **sim_kwargs)
        s = summarise(result["trades"])
        sensitivity[f"{cost}bps"] = {
            "trades": s.get("trades", 0),
            "pf": s.get("profit_factor"),
            "expectancy_r": s.get("expectancy_r"),
        }
    report = {
        "splits": splits,
        "gate": gate_check(splits),
        "cost_sensitivity": sensitivity,
        "sim_stats": base["stats"],
        "open_at_end": base["open_at_end"],
    }
    overall = splits["overall"]
    val = splits["validation_2025_2026"]
    print(
        f"{name}: trades={overall.get('trades')} win%={overall.get('win_rate_pct')} "
        f"PF={overall.get('profit_factor')} exp={overall.get('expectancy_r')}R "
        f"total={overall.get('total_r')}R DD={overall.get('max_drawdown_realised_equity_pct')}% "
        f"| val trades={val.get('trades')} PF={val.get('profit_factor')} "
        f"exp={val.get('expectancy_r')}R | gate={'PASS' if report['gate']['pass'] else 'FAIL'} "
        f"{[k for k, v in report['gate']['checks'].items() if not v]}"
    )
    return report, base["trades"]


def main() -> int:
    candles = load_backtest_candles(
        BACKTEST_SYMBOLS, "2023-01", "2026-11", ROOT / "data" / "cache")
    prep = prepare(candles)

    funding = load_funding(BACKTEST_SYMBOLS, ROOT / "data" / "cache" / "funding")
    funding_available = [s for s, v in funding.items() if v]
    print(f"Funding history available for {len(funding_available)}/"
          f"{len(BACKTEST_SYMBOLS)} symbols: {funding_available}")

    report: dict = {
        "author": "Ayomide Olaniran Timothy (@Ayomide9ja)",
        "declared_before_testing": "research/V2_HYPOTHESES.md",
        "data": "Binance Vision spot 4H proxy, fixed 24-pair universe, Jan 2023-Nov 2026",
        "base_costs_bps_each_side": 15,
        "funding_history_symbols_available": funding_available,
        "variants": {},
    }

    # Baseline reproduction + audit.
    baseline_report, baseline_trades = run_variant(
        "v1.1_baseline", v1_candidates, candles, prep)
    report["variants"]["v1.1_baseline"] = baseline_report
    zero_cost = simulate(candles, prep, v1_candidates, cost_bps=0)
    report["v1_audit"] = audit_v1(
        baseline_trades, zero_cost["trades"], baseline_report["sim_stats"])
    print(json.dumps(report["v1_audit"], indent=2))

    variants = [
        ("v2a_breadth_momentum", v2a_candidates, {}),
        ("v2b_xs_vol_adj_rs", v2b_candidates,
         {"max_positions": 2, "max_entries_per_day": 1}),
        ("v2c_limit_pullback", v2c_candidates,
         {"entry_cost_fn": lambda c: max(c - 5, 0)}),
        ("v2d_trailing_atr_exit", v2d_candidates, {}),
        ("v2e_regime_adaptive", v2e_candidates, {"min_reward_risk": 1.30}),
        ("v2f_concentration_capped", v1_candidates,
         {"max_positions": 2, "max_entries_per_day": 1}),
    ]
    if len(funding_available) >= 20:
        variants.append(("v2g_funding_breadth", make_v2g_candidates(funding), {}))
    else:
        report["variants"]["v2g_funding_breadth"] = {
            "status": "not tested - clean historical funding unavailable "
                      f"for enough of the universe ({len(funding_available)}/24 symbols)"}
        print("v2g_funding_breadth: NOT TESTED (funding history unavailable)")

    for name, fn, kwargs in variants:
        variant_report, trades = run_variant(name, fn, candles, prep, **kwargs)
        if name == "v2e_regime_adaptive":
            variant_report["by_sleeve"] = {
                sleeve: summarise([t for t in trades if t.get("sleeve") == sleeve])
                for sleeve in ("momentum", "oversold_bounce")
            }
            print("  sleeves:", json.dumps(variant_report["by_sleeve"]))
        report["variants"][name] = variant_report

    output = ROOT / "research" / "v2_results.json"
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
