#!/usr/bin/env python3
"""
Ayomide's Bybit Crypto Signal Bot (paper-first)

Author: Ayomide Olaniran Timothy (@Ayomide9ja)

Researches liquid USDT perpetual futures pairs and produces 1-4 day F1
symmetric long/short paper signals: entry zone, maximum chase price, stop
loss, take profits, expiry, invalidation, costs and position size. The v1.1
spot long-only scanner is retained for research comparison (--strategy v1).

Safety boundary:
- Public market data only. No API key is read and no order can be placed.
- Bybit is tried first. If Bybit's public API is unreachable from the machine
  running the bot (for example a country block), OKX public perpetual-swap
  data for established USDT pairs is used as a clearly labelled fallback.
  Always verify the live Bybit price, spread, funding and pair availability
  before acting. F1 failed the full live gate, so this is a paper forward
  test only (review after 50 closed paper signals or 8 weeks).
- A signal is a research prompt, not a promise of profit.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

BAR_MS = 4 * 60 * 60 * 1000
USER_AGENT = "Ayomide9jaBybitSignalBot/1.0 (+public-market-data-only)"

EXCLUDED_BASES = {
    "USDT", "USDC", "DAI", "FDUSD", "TUSD", "USDE", "USDS", "USD1", "PYUSD",
    "EUR", "GBP", "AUD", "JPY", "BRL", "TRY", "RUB", "UAH", "NGN", "KES",
    "XUSD", "USD", "UST", "BUSD", "USDP", "GUSD", "LUSD", "FRAX", "SUSD",
    "RLUSD", "USDG", "USDD", "USDF", "USDX", "AUSD", "USDL", "USDY",
}

# When Bybit data is unreachable and OKX is used as a fallback, restrict the
# scan to established pairs that are normally listed on Bybit spot. This list
# is a safety filter, not a guarantee: I must still verify the pair on
# Bybit. When Bybit itself answers, its live ticker list is used instead.
BYBIT_KNOWN_SPOT_SYMBOLS = {
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT",
    "LINKUSDT", "AVAXUSDT", "DOTUSDT", "LTCUSDT", "BCHUSDT", "NEARUSDT",
    "UNIUSDT", "ATOMUSDT", "FILUSDT", "APTUSDT", "ARBUSDT", "OPUSDT",
    "INJUSDT", "SUIUSDT", "SEIUSDT", "TIAUSDT", "PEPEUSDT", "WIFUSDT",
    "TRXUSDT", "XLMUSDT", "HBARUSDT", "ETCUSDT", "ICPUSDT", "VETUSDT",
    "ALGOUSDT", "RENDERUSDT", "FETUSDT", "GRTUSDT", "SANDUSDT", "MANAUSDT",
    "AXSUSDT", "AAVEUSDT", "LDOUSDT", "CRVUSDT", "SNXUSDT", "COMPUSDT",
    "EOSUSDT", "XTZUSDT", "THETAUSDT", "FLOWUSDT", "KAVAUSDT", "ROSEUSDT",
    "ZILUSDT", "ENJUSDT", "CHZUSDT", "GALAUSDT", "APEUSDT", "GMTUSDT",
    "ARUSDT", "DYDXUSDT", "IMXUSDT", "MINAUSDT", "CELOUSDT", "NEOUSDT",
    "IOTAUSDT", "ZECUSDT", "DASHUSDT", "HYPEUSDT", "ENAUSDT", "ONDOUSDT",
    "TAOUSDT", "VIRTUALUSDT", "PUMPUSDT", "TRUMPUSDT", "STRKUSDT", "WLDUSDT",
    "JUPUSDT", "PYTHUSDT", "JTOUSDT", "ORDIUSDT", "BONKUSDT", "FLOKIUSDT",
    "SHIBUSDT", "BNBUSDT", "XAUTUSDT", "TONUSDT", "KASUSDT", "MNTUSDT",
}

# Fixed, established universe for the historical test. Using today's dynamic
# top-volume list for history would introduce look-ahead/survivorship bias.
BACKTEST_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT",
    "LINKUSDT", "AVAXUSDT", "DOTUSDT", "LTCUSDT", "BCHUSDT", "NEARUSDT",
    "UNIUSDT", "ATOMUSDT", "FILUSDT", "APTUSDT", "ARBUSDT", "OPUSDT",
    "INJUSDT", "SUIUSDT", "SEIUSDT", "TIAUSDT", "PEPEUSDT", "WIFUSDT",
]


@dataclass(frozen=True)
class Candle:
    ts: int  # opening time, milliseconds UTC
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float

    @property
    def close_ts(self) -> int:
        return self.ts + BAR_MS


@dataclass
class Ticker:
    symbol: str
    last: float
    turnover24h: float
    bid: Optional[float] = None
    ask: Optional[float] = None
    funding_rate: Optional[float] = None

    @property
    def spread_pct(self) -> Optional[float]:
        if not self.bid or not self.ask or self.ask <= 0:
            return None
        return (self.ask - self.bid) / self.ask * 100.0


@dataclass
class Indicators:
    ema20: list[Optional[float]]
    ema50: list[Optional[float]]
    rsi14: list[Optional[float]]
    atr14: list[Optional[float]]


def utc_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def fetch_json(url: str, timeout: int = 25) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_bytes(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def is_excluded_symbol(symbol: str) -> bool:
    if not symbol.endswith("USDT"):
        return True
    base = symbol[:-4]
    if base in EXCLUDED_BASES:
        return True
    if base.endswith(("3L", "3S", "5L", "5S", "BULL", "BEAR")):
        return True
    # Tokenised stocks/ETFs (for example XNVDA, XSOXL) are not crypto signals.
    if base.startswith("X") and base not in {"XRP", "XLM", "XMR", "XTZ", "XDC", "XEC", "XVG", "XEM", "XAUT"}:
        return True
    return False


# ---------------------------------------------------------------------------
# Public market data: Bybit first, OKX fallback
# ---------------------------------------------------------------------------

def bybit_tickers(category: str = "spot") -> list[Ticker]:
    data = fetch_json(f"https://api.bybit.com/v5/market/tickers?category={category}")
    if data.get("retCode") != 0:
        raise RuntimeError(f"Bybit tickers error: {data.get('retMsg')}")
    out: list[Ticker] = []
    for row in data["result"]["list"]:
        symbol = row["symbol"]
        if is_excluded_symbol(symbol):
            continue
        out.append(
            Ticker(
                symbol=symbol,
                last=float(row["lastPrice"]),
                turnover24h=float(row.get("turnover24h") or 0),
                bid=float(row["bid1Price"]) if row.get("bid1Price") else None,
                ask=float(row["ask1Price"]) if row.get("ask1Price") else None,
                funding_rate=(
                    float(row["fundingRate"])
                    if row.get("fundingRate") not in (None, "")
                    else None
                ),
            )
        )
    return out


def bybit_candles(symbol: str, limit: int = 1000, category: str = "spot") -> list[Candle]:
    query = urllib.parse.urlencode(
        {"category": category, "symbol": symbol, "interval": "240", "limit": str(limit)}
    )
    data = fetch_json(f"https://api.bybit.com/v5/market/kline?{query}")
    if data.get("retCode") != 0:
        raise RuntimeError(f"Bybit kline error for {symbol}: {data.get('retMsg')}")
    now_ms = int(time.time() * 1000)
    candles = []
    for row in data["result"]["list"]:
        candle = Candle(
            ts=int(row[0]),
            open=float(row[1]),
            high=float(row[2]),
            low=float(row[3]),
            close=float(row[4]),
            volume=float(row[5]),
            quote_volume=float(row[6]),
        )
        if candle.close_ts <= now_ms:  # closed 4H candles only
            candles.append(candle)
    return sorted(candles, key=lambda c: c.ts)


def okx_tickers(inst_type: str = "SPOT") -> list[Ticker]:
    data = fetch_json(f"https://www.okx.com/api/v5/market/tickers?instType={inst_type}")
    if data.get("code") != "0":
        raise RuntimeError(f"OKX tickers error: {data.get('msg')}")
    out: list[Ticker] = []
    for row in data["data"]:
        inst = row["instId"]
        if inst_type == "SWAP":
            if not inst.endswith("-USDT-SWAP"):
                continue
            symbol = inst.replace("-USDT-SWAP", "USDT")
        else:
            if not inst.endswith("-USDT"):
                continue
            symbol = inst.replace("-", "")
        if is_excluded_symbol(symbol):
            continue
        last = float(row["last"])
        # OKX volCcy24h is quote-currency volume for spot, but base-currency
        # volume for swaps; convert swaps to approximate USDT turnover.
        turnover = float(row.get("volCcy24h") or 0)
        if inst_type == "SWAP":
            turnover *= last
        out.append(
            Ticker(
                symbol=symbol,
                last=last,
                turnover24h=turnover,
                bid=float(row["bidPx"]) if row.get("bidPx") else None,
                ask=float(row["askPx"]) if row.get("askPx") else None,
            )
        )
    return out


def okx_candles(symbol: str, limit: int = 300, swap: bool = False) -> list[Candle]:
    inst = f"{symbol[:-4]}-USDT-SWAP" if swap else f"{symbol[:-4]}-USDT"
    query = urllib.parse.urlencode({"instId": inst, "bar": "4H", "limit": str(limit)})
    data = fetch_json(f"https://www.okx.com/api/v5/market/candles?{query}")
    if data.get("code") != "0":
        raise RuntimeError(f"OKX candles error for {symbol}: {data.get('msg')}")
    candles = []
    for row in data["data"]:
        # OKX confirm flag: 1 = closed candle, 0 = still forming.
        if len(row) > 8 and row[8] != "1":
            continue
        candles.append(
            Candle(
                ts=int(row[0]),
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
                quote_volume=float(row[7] if len(row) > 7 else row[6]),
            )
        )
    return sorted(candles, key=lambda c: c.ts)


def bybit_funding_rate(symbol: str) -> Optional[float]:
    query = urllib.parse.urlencode({"category": "linear", "symbol": symbol})
    data = fetch_json(f"https://api.bybit.com/v5/market/tickers?{query}")
    if data.get("retCode") != 0 or not data["result"]["list"]:
        return None
    value = data["result"]["list"][0].get("fundingRate")
    return float(value) if value not in (None, "") else None


def okx_funding_rate(symbol: str) -> Optional[float]:
    inst = f"{symbol[:-4]}-USDT-SWAP"
    query = urllib.parse.urlencode({"instId": inst})
    data = fetch_json(f"https://www.okx.com/api/v5/public/funding-rate?{query}")
    if data.get("code") != "0" or not data["data"]:
        return None
    value = data["data"][0].get("fundingRate")
    return float(value) if value not in (None, "") else None


def load_market(
    source: str, top: int, min_turnover: float, market: str = "spot"
) -> tuple[str, list[Ticker], dict[str, list[Candle]], dict[str, Optional[float]], list[str]]:
    """Return (actual_source, tickers, candles, funding_rates, warnings).

    market="spot" is the v1.1 scanner; market="linear" is the F1 USDT
    perpetual-futures scanner (OKX SWAP fallback when Bybit is unreachable).
    """
    warnings: list[str] = []
    actual = source
    bybit_category = "linear" if market == "linear" else "spot"
    okx_inst_type = "SWAP" if market == "linear" else "SPOT"
    if source in ("auto", "bybit"):
        try:
            tickers = bybit_tickers(bybit_category)
            actual = "bybit"
        except Exception as exc:
            if source == "bybit":
                raise
            warnings.append(f"Bybit public API unavailable from this machine ({exc}); used OKX fallback data.")
            tickers = okx_tickers(okx_inst_type)
            actual = "okx-fallback"
    else:
        tickers = okx_tickers(okx_inst_type)
        actual = "okx"

    selected = [
        t for t in sorted(tickers, key=lambda x: x.turnover24h, reverse=True)
        if t.turnover24h >= min_turnover
        and (t.spread_pct is None or t.spread_pct <= 0.30)
        and (actual == "bybit" or t.symbol in BYBIT_KNOWN_SPOT_SYMBOLS)
    ][:top]
    if not any(t.symbol == "BTCUSDT" for t in selected):
        btc = next((t for t in tickers if t.symbol == "BTCUSDT"), None)
        if btc:
            selected.append(btc)

    def one(ticker: Ticker) -> tuple[str, list[Candle]]:
        if actual == "bybit":
            return ticker.symbol, bybit_candles(ticker.symbol, category=bybit_category)
        return ticker.symbol, okx_candles(ticker.symbol, swap=(market == "linear"))

    candles: dict[str, list[Candle]] = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(one, t): t.symbol for t in selected}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                _, rows = future.result()
                if len(rows) >= 120:
                    candles[symbol] = rows
                else:
                    warnings.append(f"{symbol}: only {len(rows)} closed 4H candles; skipped.")
            except Exception as exc:
                warnings.append(f"{symbol}: candle fetch failed ({exc}); skipped.")

    funding_fetch = bybit_funding_rate if actual == "bybit" else okx_funding_rate
    ticker_funding = {t.symbol: t.funding_rate for t in selected}
    funding_rates: dict[str, Optional[float]] = {
        symbol: ticker_funding.get(symbol) for symbol in candles
    }
    missing_funding = [s for s, v in funding_rates.items() if v is None]
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(funding_fetch, symbol): symbol for symbol in missing_funding}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                funding_rates[symbol] = future.result()
            except Exception:
                funding_rates[symbol] = None
    return actual, selected, candles, funding_rates, warnings


# ---------------------------------------------------------------------------
# Indicators and the predeclared signal rules
# ---------------------------------------------------------------------------

def ema_series(values: list[float], period: int) -> list[Optional[float]]:
    out: list[Optional[float]] = [None] * len(values)
    if len(values) < period:
        return out
    k = 2.0 / (period + 1.0)
    value = sum(values[:period]) / period
    out[period - 1] = value
    for i in range(period, len(values)):
        value = values[i] * k + value * (1.0 - k)
        out[i] = value
    return out


def rsi_series(values: list[float], period: int = 14) -> list[Optional[float]]:
    out: list[Optional[float]] = [None] * len(values)
    if len(values) <= period:
        return out
    gains = []
    losses = []
    for i in range(1, period + 1):
        change = values[i] - values[i - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    out[period] = 100.0 if avg_loss == 0 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    for i in range(period + 1, len(values)):
        change = values[i] - values[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(change, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-change, 0.0)) / period
        out[i] = 100.0 if avg_loss == 0 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    return out


def atr_series(candles: list[Candle], period: int = 14) -> list[Optional[float]]:
    out: list[Optional[float]] = [None] * len(candles)
    if len(candles) <= period:
        return out
    true_ranges: list[float] = []
    for i in range(1, len(candles)):
        c = candles[i]
        prev_close = candles[i - 1].close
        true_ranges.append(max(c.high - c.low, abs(c.high - prev_close), abs(c.low - prev_close)))
    value = sum(true_ranges[:period]) / period
    out[period] = value
    for i in range(period + 1, len(candles)):
        value = (value * (period - 1) + true_ranges[i - 1]) / period
        out[i] = value
    return out


def indicators(candles: list[Candle]) -> Indicators:
    closes = [c.close for c in candles]
    return Indicators(
        ema20=ema_series(closes, 20),
        ema50=ema_series(closes, 50),
        rsi14=rsi_series(closes, 14),
        atr14=atr_series(candles, 14),
    )


def pct_change(new: float, old: float) -> float:
    return (new / old - 1.0) * 100.0 if old else 0.0


def evaluate_signal(
    symbol: str,
    candles: list[Candle],
    ind: Indicators,
    index: int,
    btc_candles: list[Candle],
    btc_ind: Indicators,
    btc_index_by_ts: dict[int, int],
    min_score: float = 0.0,
) -> dict:
    """Evaluate the exact v1 rules at a closed 4H candle.

    Hypothesis: in a BTC uptrend, liquid coins already trending up on 4H,
    outperforming BTC over 7 days, with expanding volume and momentum that is
    strong but not stretched, continue far enough within 4 days to reach 2R
    more often than the 33.3% break-even rate implied by a 2R target.
    """
    result: dict = {
        "symbol": symbol, "direction": "long", "direction_sign": 1,
        "is_signal": False, "reasons_failed": [], "score": 0.0,
    }
    if index < 70 or index >= len(candles):
        result["reasons_failed"].append("not enough history")
        return result

    candle = candles[index]
    btc_i = btc_index_by_ts.get(candle.ts)
    if btc_i is None or btc_i < 70:
        result["reasons_failed"].append("BTC reference candle missing")
        return result

    ema20 = ind.ema20[index]
    ema50 = ind.ema50[index]
    ema50_prev = ind.ema50[index - 6]
    rsi = ind.rsi14[index]
    atr = ind.atr14[index]
    btc_ema20 = btc_ind.ema20[btc_i]
    btc_ema50 = btc_ind.ema50[btc_i]
    if None in (ema20, ema50, ema50_prev, rsi, atr, btc_ema20, btc_ema50) or atr <= 0:
        result["reasons_failed"].append("indicators not ready")
        return result

    close = candle.close
    return_3d = pct_change(close, candles[index - 18].close)
    return_7d = pct_change(close, candles[index - 42].close)
    btc_return_7d = pct_change(btc_candles[btc_i].close, btc_candles[btc_i - 42].close)
    relative_strength_7d = return_7d - btc_return_7d

    recent_volume = statistics.mean(c.quote_volume for c in candles[index - 5:index + 1])
    prior_volume = statistics.mean(c.quote_volume for c in candles[index - 47:index - 5])
    volume_ratio = recent_volume / prior_volume if prior_volume > 0 else 0.0

    high_10d = max(c.high for c in candles[index - 59:index + 1])
    distance_below_high_pct = pct_change(close, high_10d)  # negative or zero
    extension_atr = (close - ema20) / atr
    atr_pct = atr / close * 100.0
    swing_low = min(c.low for c in candles[index - 11:index + 1])

    # Score is for ranking only; every gate below must still pass.
    score = 0.0
    score += max(0.0, min(relative_strength_7d, 20.0)) / 20.0 * 35.0
    trend_separation = max(0.0, pct_change(ema20, ema50))
    score += min(trend_separation, 5.0) / 5.0 * 20.0
    score += max(0.0, min(volume_ratio - 0.7, 1.3)) / 1.3 * 20.0
    score += max(0.0, 1.0 - abs(distance_below_high_pct) / 5.0) * 15.0
    score += max(0.0, 1.0 - abs(rsi - 60.0) / 20.0) * 10.0

    failed: list[str] = []
    btc_regime_ok = btc_candles[btc_i].close > btc_ema50 and btc_ema20 > btc_ema50
    if not btc_regime_ok:
        failed.append("BTC regime is not an uptrend")
    if not (close > ema20 > ema50 and ema50 > ema50_prev):
        failed.append("4H trend stack is not up")
    if symbol == "BTCUSDT":
        if return_7d < 3.0:
            failed.append("BTC 7d momentum below +3%")
    elif relative_strength_7d < 3.0:
        failed.append("7d relative strength vs BTC below +3pp")
    if return_3d <= 0:
        failed.append("3d momentum is not positive")
    if not (52.0 <= rsi <= 70.0):
        failed.append("RSI outside 52-70")
    if extension_atr > 1.2:
        failed.append("price is stretched >1.2 ATR above EMA20")
    if distance_below_high_pct < -5.0:
        failed.append("price is >5% below the 10d high")
    if volume_ratio < 1.10:
        failed.append("volume expansion below 1.10x")
    if not (0.8 <= atr_pct <= 6.0):
        failed.append("ATR% outside 0.8%-6.0%")

    planned_entry = close
    stop_loss = min(planned_entry - 1.25 * atr, swing_low - 0.10 * atr)
    risk_per_unit = planned_entry - stop_loss
    risk_pct = risk_per_unit / planned_entry * 100.0 if planned_entry else 999.0
    if risk_per_unit <= 0 or risk_pct > 10.0:
        failed.append("structural stop is wider than 10%")
    if risk_pct < 1.5:
        failed.append("stop is too tight (<1.5%) for 4H noise/fees")
    if score < min_score:
        failed.append(f"score below {min_score:.0f}")

    take_profit_1 = planned_entry + 1.0 * risk_per_unit
    take_profit_2 = planned_entry + 2.0 * risk_per_unit

    result.update(
        {
            "score": round(score, 2),
            "signal_time": utc_iso(candle.close_ts),
            "signal_ts": candle.close_ts,
            "close": close,
            "ema20": ema20,
            "ema50": ema50,
            "rsi14": round(rsi, 2),
            "atr14": atr,
            "atr_pct": round(atr_pct, 3),
            "return_3d_pct": round(return_3d, 3),
            "return_7d_pct": round(return_7d, 3),
            "btc_return_7d_pct": round(btc_return_7d, 3),
            "relative_strength_7d_pp": round(relative_strength_7d, 3),
            "volume_ratio": round(volume_ratio, 3),
            "distance_below_10d_high_pct": round(distance_below_high_pct, 3),
            "extension_atr": round(extension_atr, 3),
            "btc_regime_ok": btc_regime_ok,
            "entry_zone_low": planned_entry,
            "entry_zone_high": planned_entry + 0.30 * atr,
            "max_chase_price": planned_entry + 0.50 * atr,
            "stop_loss": stop_loss,
            "take_profit_1": take_profit_1,
            "take_profit_2": take_profit_2,
            "risk_pct": round(risk_pct, 3),
            "reward_risk_to_tp2": 2.0,
            "expiry_time": utc_iso(candle.close_ts + 4 * 24 * 60 * 60 * 1000),
            "expiry_ts": candle.close_ts + 4 * 24 * 60 * 60 * 1000,
            "reasons_failed": failed,
            "is_signal": not failed,
        }
    )
    return result


# ---------------------------------------------------------------------------
# F1 symmetric futures long/short (researched 19 Dec 2026, paper forward test)
# ---------------------------------------------------------------------------

FUTURES_COST_BPS_PER_SIDE = 8.5  # 5.5 bps taker fee + 3 bps slippage/spread
FUTURES_FEE_BPS_PER_SIDE = 5.5
FUTURES_SLIPPAGE_BPS_PER_SIDE = 3.0
FUNDING_GUARD = 0.001  # 0.10% per interval, crowded-side exclusion
# Cost-clearance filter from docs/V2_RESEARCH.md: TP2 target at least ~0.5%
# of price and at least 3x round-trip cost (17 bps -> 0.51%).
MIN_TARGET_PCT = max(0.5, 3.0 * 2 * FUTURES_COST_BPS_PER_SIDE / 100.0)


def evaluate_short_signal(
    symbol: str,
    candles: list[Candle],
    ind: Indicators,
    index: int,
    btc_candles: list[Candle],
    btc_ind: Indicators,
    btc_index_by_ts: dict[int, int],
    min_score: float = 50.0,
) -> dict:
    """Exact mirror of the v1 long rules for F1 shorts.

    Matches research/futures_research.py FuturesSignals.short_eval:
    BTC down-regime, coin trend stack down with EMA50 falling, 7d relative
    weakness vs BTC <= -3pp (BTC itself 7d <= -3%), 3d return negative,
    RSI 30-48, no more than 1.2 ATR below EMA20, within 5% above the 10d
    low, volume >= 1.10x, ATR% 0.8-6.0, mirrored score >= 50, structural
    stop above entry with 1.5%-10% risk width.
    """
    result: dict = {
        "symbol": symbol, "direction": "short", "direction_sign": -1,
        "is_signal": False, "reasons_failed": [], "score": 0.0,
    }
    if index < 70 or index >= len(candles):
        result["reasons_failed"].append("not enough history")
        return result
    candle = candles[index]
    btc_i = btc_index_by_ts.get(candle.ts)
    if btc_i is None or btc_i < 70:
        result["reasons_failed"].append("BTC reference candle missing")
        return result
    ema20, ema50 = ind.ema20[index], ind.ema50[index]
    ema50_prev = ind.ema50[index - 6]
    rsi, atr = ind.rsi14[index], ind.atr14[index]
    btc_ema20, btc_ema50 = btc_ind.ema20[btc_i], btc_ind.ema50[btc_i]
    if None in (ema20, ema50, ema50_prev, rsi, atr, btc_ema20, btc_ema50) or atr <= 0:
        result["reasons_failed"].append("indicators not ready")
        return result

    close = candle.close
    return_3d = pct_change(close, candles[index - 18].close)
    return_7d = pct_change(close, candles[index - 42].close)
    btc_return_7d = pct_change(btc_candles[btc_i].close, btc_candles[btc_i - 42].close)
    relative_strength_7d = return_7d - btc_return_7d
    recent_volume = statistics.mean(c.quote_volume for c in candles[index - 5:index + 1])
    prior_volume = statistics.mean(c.quote_volume for c in candles[index - 47:index - 5])
    volume_ratio = recent_volume / prior_volume if prior_volume > 0 else 0.0
    low_10d = min(c.low for c in candles[index - 59:index + 1])
    distance_above_low_pct = pct_change(close, low_10d)
    extension_atr = (close - ema20) / atr
    atr_pct = atr / close * 100.0
    swing_high = max(c.high for c in candles[index - 11:index + 1])

    # Mirrored score (same construction as the research code).
    score = 0.0
    score += max(0.0, min(-relative_strength_7d, 20.0)) / 20.0 * 35.0
    trend_sep = max(0.0, pct_change(ema50, ema20))
    score += min(trend_sep, 5.0) / 5.0 * 20.0
    score += max(0.0, min(volume_ratio - 0.7, 1.3)) / 1.3 * 20.0
    score += max(0.0, 1.0 - abs(distance_above_low_pct) / 5.0) * 15.0
    score += max(0.0, 1.0 - abs(rsi - 40.0) / 20.0) * 10.0

    failed: list[str] = []
    btc_down = btc_candles[btc_i].close < btc_ema50 and btc_ema20 < btc_ema50
    if not btc_down:
        failed.append("BTC regime is not a downtrend")
    if not (close < ema20 < ema50 and ema50 < ema50_prev):
        failed.append("4H trend stack is not down")
    if symbol == "BTCUSDT":
        if return_7d > -3.0:
            failed.append("BTC 7d momentum above -3%")
    elif relative_strength_7d > -3.0:
        failed.append("7d relative weakness vs BTC above -3pp")
    if return_3d >= 0:
        failed.append("3d momentum is not negative")
    if not (30.0 <= rsi <= 48.0):
        failed.append("RSI outside 30-48")
    if extension_atr < -1.2:
        failed.append("price is stretched >1.2 ATR below EMA20")
    if distance_above_low_pct > 5.0:
        failed.append("price is >5% above the 10d low")
    if volume_ratio < 1.10:
        failed.append("volume expansion below 1.10x")
    if not (0.8 <= atr_pct <= 6.0):
        failed.append("ATR% outside 0.8%-6.0%")

    planned_entry = close
    stop_loss = max(planned_entry + 1.25 * atr, swing_high + 0.10 * atr)
    risk_per_unit = stop_loss - planned_entry
    risk_pct = risk_per_unit / planned_entry * 100.0 if planned_entry else 999.0
    if risk_per_unit <= 0 or risk_pct > 10.0:
        failed.append("structural stop is wider than 10%")
    if risk_pct < 1.5:
        failed.append("stop is too tight (<1.5%) for 4H noise/fees")
    if score < min_score:
        failed.append(f"score below {min_score:.0f}")

    result.update({
        "score": round(score, 2),
        "signal_time": utc_iso(candle.close_ts),
        "signal_ts": candle.close_ts,
        "close": close,
        "ema20": ema20,
        "ema50": ema50,
        "rsi14": round(rsi, 2),
        "atr14": atr,
        "atr_pct": round(atr_pct, 3),
        "return_3d_pct": round(return_3d, 3),
        "return_7d_pct": round(return_7d, 3),
        "btc_return_7d_pct": round(btc_return_7d, 3),
        "relative_strength_7d_pp": round(relative_strength_7d, 3),
        "volume_ratio": round(volume_ratio, 3),
        "distance_above_10d_low_pct": round(distance_above_low_pct, 3),
        "extension_atr": round(extension_atr, 3),
        "btc_regime_down": btc_down,
        "entry_zone_low": planned_entry - 0.30 * atr,
        "entry_zone_high": planned_entry,
        "max_chase_price": planned_entry - 0.50 * atr,
        "stop_loss": stop_loss,
        "take_profit_1": planned_entry - 1.0 * risk_per_unit,
        "take_profit_2": planned_entry - 2.0 * risk_per_unit,
        "risk_pct": round(risk_pct, 3),
        "reward_risk_to_tp2": 2.0,
        "expiry_time": utc_iso(candle.close_ts + 4 * 24 * 60 * 60 * 1000),
        "expiry_ts": candle.close_ts + 4 * 24 * 60 * 60 * 1000,
        "reasons_failed": failed,
        "is_signal": not failed,
    })
    return result


def add_futures_economics(
    signal: dict,
    account_usdt: float,
    risk_pct: float,
    funding_rate: Optional[float],
    funding_settlements_assumed: int = 8,
) -> dict:
    """Direction-aware sizing plus points/%/ATR/R and net-after-costs maths.

    Costs follow the research assumptions: 8.5 bps adverse per side
    (5.5 bps taker fee + 3 bps slippage/spread). Funding is estimated at the
    current rate over an assumed 8 settlements (~2.7 days, near the 2.52-day
    average hold in research); it is an estimate, not a promise, and the
    actual rate changes every interval.
    """
    signal = dict(signal)
    direction = signal.get("direction_sign", 1 if signal.get("direction") != "short" else -1)
    entry = signal["close"]
    risk_per_unit = abs(entry - signal["stop_loss"])
    risk_usdt = account_usdt * risk_pct / 100.0
    quantity = risk_usdt / risk_per_unit if risk_per_unit > 0 else 0.0
    notional = quantity * entry
    max_notional = account_usdt * 0.25  # researched cap: 25% of equity per coin
    capped = False
    if notional > max_notional:
        quantity = max_notional / entry
        notional = max_notional
        risk_usdt = quantity * risk_per_unit
        capped = True

    atr = signal.get("atr14") or 0.0

    def move(level: float) -> dict:
        points = direction * (level - entry)
        return {
            "points": round(points, 6),
            "pct": round(points / entry * 100.0, 3) if entry else None,
            "atr_multiple": round(points / atr, 3) if atr else None,
            "r_multiple": round(points / risk_per_unit, 3) if risk_per_unit else None,
        }

    fees_usdt = notional * 2 * FUTURES_FEE_BPS_PER_SIDE / 10_000.0
    slippage_usdt = notional * 2 * FUTURES_SLIPPAGE_BPS_PER_SIDE / 10_000.0
    funding_cost_usdt = (
        direction * funding_rate * funding_settlements_assumed * notional
        if funding_rate is not None else None
    )
    total_cost_usdt = fees_usdt + slippage_usdt + (funding_cost_usdt or 0.0)

    def net(level: float) -> dict:
        gross = direction * (level - entry) * quantity
        net_pnl = gross - total_cost_usdt
        return {
            "gross_pnl_usdt": round(gross, 2),
            "net_pnl_usdt": round(net_pnl, 2),
            "net_r": round(net_pnl / risk_usdt, 3) if risk_usdt else None,
        }

    tp2_move_pct = abs(signal["take_profit_2"] - entry) / entry * 100.0 if entry else 0.0
    signal["position_size"] = {
        "account_usdt_assumed": account_usdt,
        "risk_pct_assumed": risk_pct,
        "risk_usdt_at_stop": round(risk_usdt, 2),
        "quantity": quantity,
        "notional_usdt": round(notional, 2),
        "capped_at_25pct_of_account": capped,
    }
    signal["economics"] = {
        "entry_reference": entry,
        "atr14": atr,
        "stop_move": move(signal["stop_loss"]),
        "tp1_move": move(signal["take_profit_1"]),
        "tp2_move": move(signal["take_profit_2"]),
        "estimated_fees_usdt": round(fees_usdt, 2),
        "estimated_slippage_spread_usdt": round(slippage_usdt, 2),
        "funding_rate_per_interval": funding_rate,
        "funding_settlements_assumed": funding_settlements_assumed,
        "estimated_funding_cost_usdt": (
            round(funding_cost_usdt, 2) if funding_cost_usdt is not None else None
        ),
        "estimated_total_cost_usdt": round(total_cost_usdt, 2),
        "tp1_net": net(signal["take_profit_1"]),
        "tp2_net": net(signal["take_profit_2"]),
        "min_target_pct_required": round(MIN_TARGET_PCT, 3),
        "cost_clearance_ok": bool(
            tp2_move_pct >= MIN_TARGET_PCT and net(signal["take_profit_2"])["net_pnl_usdt"] > 0
        ),
    }
    return signal


def select_futures_signals(
    signals: list[dict],
    open_positions: list[dict],
    max_positions: int = 4,
    max_per_direction: int = 2,
) -> tuple[list[dict], list[dict]]:
    """Apply the researched correlation caps: max 4 concurrent, max 2 per
    direction, one position per symbol. Signals must arrive score-sorted."""
    selected: list[dict] = []
    rejected: list[dict] = []
    open_symbols = {p.get("symbol") for p in open_positions}
    direction_counts = {
        "long": sum(1 for p in open_positions if p.get("direction", "long") == "long"),
        "short": sum(1 for p in open_positions if p.get("direction") == "short"),
    }
    total = len(open_positions)
    for signal in signals:
        direction = signal.get("direction", "long")
        if signal["symbol"] in open_symbols:
            rejected.append({**signal, "cap_reason": "symbol already open in paper journal"})
        elif total >= max_positions:
            rejected.append({**signal, "cap_reason": "max 4 concurrent paper positions reached"})
        elif direction_counts.get(direction, 0) >= max_per_direction:
            rejected.append({**signal, "cap_reason": f"max 2 {direction} paper positions reached"})
        else:
            selected.append(signal)
            open_symbols.add(signal["symbol"])
            direction_counts[direction] = direction_counts.get(direction, 0) + 1
            total += 1
    return selected, rejected


def load_open_paper_positions(paper_file: Optional[str], now_ts: int) -> list[dict]:
    if not paper_file:
        return []
    path = Path(paper_file)
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return [
        row for row in rows
        if row.get("paper_status", "open") == "open"
        and (row.get("expiry_ts") or 0) > now_ts
    ]


def add_position_size(signal: dict, account_usdt: float, risk_pct: float) -> dict:
    risk_usdt = account_usdt * risk_pct / 100.0
    entry = signal["entry_zone_low"]
    risk_per_unit = entry - signal["stop_loss"]
    quantity = risk_usdt / risk_per_unit if risk_per_unit > 0 else 0.0
    notional = quantity * entry
    max_notional = account_usdt * 0.25  # spot, no leverage; max 25% in one coin
    capped = False
    if notional > max_notional:
        quantity = max_notional / entry
        notional = max_notional
        risk_usdt = quantity * risk_per_unit
        capped = True
    signal = dict(signal)
    signal["position_size"] = {
        "account_usdt_assumed": account_usdt,
        "risk_pct_assumed": risk_pct,
        "risk_usdt_at_stop": round(risk_usdt, 2),
        "quantity": quantity,
        "notional_usdt": round(notional, 2),
        "capped_at_25pct_of_account": capped,
    }
    return signal


def format_price(value: float) -> str:
    if value >= 1000:
        return f"{value:,.2f}"
    if value >= 1:
        return f"{value:,.4f}"
    if value >= 0.01:
        return f"{value:,.6f}"
    return f"{value:,.8f}"


def scan(args: argparse.Namespace) -> dict:
    if getattr(args, "strategy", "f1") == "f1":
        return scan_futures(args)
    actual_source, tickers, candles_by_symbol, funding_rates, warnings = load_market(
        args.source, args.top, args.min_turnover
    )
    if "BTCUSDT" not in candles_by_symbol:
        raise RuntimeError("BTCUSDT candles unavailable; cannot judge market regime.")
    btc_candles = candles_by_symbol["BTCUSDT"]
    btc_ind = indicators(btc_candles)
    btc_index = {c.ts: i for i, c in enumerate(btc_candles)}
    ticker_by_symbol = {t.symbol: t for t in tickers}

    evaluations: list[dict] = []
    for symbol, candles in candles_by_symbol.items():
        ind = indicators(candles)
        evaluation = evaluate_signal(
            symbol,
            candles,
            ind,
            len(candles) - 1,
            btc_candles,
            btc_ind,
            btc_index,
            min_score=getattr(args, "min_score", 0.0),
        )
        ticker = ticker_by_symbol.get(symbol)
        if ticker:
            evaluation["turnover24h_usdt"] = ticker.turnover24h
            evaluation["spread_pct"] = ticker.spread_pct
            evaluation["last_price"] = ticker.last
        funding = funding_rates.get(symbol)
        evaluation["funding_rate"] = funding
        evaluation["funding_rate_pct"] = round(funding * 100, 5) if funding is not None else None
        evaluation["funding_warning"] = (
            "Crowded-long warning: funding above +0.10% per interval."
            if funding is not None and funding > 0.001
            else None
        )
        evaluations.append(evaluation)

    signals = [e for e in evaluations if e["is_signal"]]
    signals.sort(key=lambda x: x["score"], reverse=True)
    signals = [add_position_size(s, args.account, args.risk_pct) for s in signals[: args.max_signals]]

    watchlist = [e for e in evaluations if not e["is_signal"]]
    # Closest to qualifying first: fewest failed gates, then highest score.
    watchlist.sort(key=lambda x: (len(x["reasons_failed"]), -x["score"]))

    btc_eval = next((e for e in evaluations if e["symbol"] == "BTCUSDT"), {})
    valid_evals = [e for e in evaluations if "ema20" in e]
    market_context = {
        "btc_close_4h": btc_eval.get("close"),
        "btc_ema20_4h": btc_eval.get("ema20"),
        "btc_ema50_4h": btc_eval.get("ema50"),
        "btc_regime_ok": btc_eval.get("btc_regime_ok"),
        "btc_return_7d_pct": btc_eval.get("return_7d_pct"),
        "universe_above_ema20_pct": round(
            sum(1 for e in valid_evals if e["close"] > e["ema20"]) / len(valid_evals) * 100, 1
        ) if valid_evals else None,
        "universe_above_ema50_pct": round(
            sum(1 for e in valid_evals if e["close"] > e["ema50"]) / len(valid_evals) * 100, 1
        ) if valid_evals else None,
        "median_relative_strength_7d_pp": round(
            statistics.median(e["relative_strength_7d_pp"] for e in valid_evals), 2
        ) if valid_evals else None,
    }

    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "market_context": market_context,
        "requested_source": args.source,
        "actual_data_source": actual_source,
        "market": "Bybit spot USDT pairs (verify pair/price on Bybit before acting)",
        "timeframe": "4H closed candles; intended holding period 1-4 days",
        "universe_scanned": len(evaluations),
        "warnings": warnings,
        "signals": signals,
        "watchlist_closest_to_qualifying": watchlist[:10],
        "risk_rules": {
            "long_only_spot": True,
            "no_leverage": True,
            "default_risk_per_trade_pct": args.risk_pct,
            "max_concurrent_positions": 4,
            "max_total_open_risk_pct": 2.0,
            "time_stop_days": 4,
            "do_not_chase_above": "max_chase_price on each signal",
        },
        "disclaimer": "Research signal only; not financial advice and not a guarantee of profit.",
    }

    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.paper_file and signals:
        append_paper_signals(Path(args.paper_file), signals, actual_source)
    return report


def scan_futures(args: argparse.Namespace) -> dict:
    """F1 symmetric futures long/short paper scan (closed 4H candles)."""
    actual_source, tickers, candles_by_symbol, funding_rates, warnings = load_market(
        args.source, args.top, args.min_turnover, market="linear"
    )
    if "BTCUSDT" not in candles_by_symbol:
        raise RuntimeError("BTCUSDT candles unavailable; cannot judge market regime.")
    btc_candles = candles_by_symbol["BTCUSDT"]
    btc_ind = indicators(btc_candles)
    btc_index = {c.ts: i for i, c in enumerate(btc_candles)}
    ticker_by_symbol = {t.symbol: t for t in tickers}
    min_score = getattr(args, "min_score", 50.0)

    evaluations: list[dict] = []
    for symbol, candles in candles_by_symbol.items():
        ind = indicators(candles)
        last = len(candles) - 1
        for evaluation in (
            evaluate_signal(symbol, candles, ind, last, btc_candles, btc_ind,
                            btc_index, min_score=min_score),
            evaluate_short_signal(symbol, candles, ind, last, btc_candles, btc_ind,
                                  btc_index, min_score=min_score),
        ):
            ticker = ticker_by_symbol.get(symbol)
            if ticker:
                evaluation["turnover24h_usdt"] = ticker.turnover24h
                evaluation["spread_pct"] = ticker.spread_pct
                evaluation["last_price"] = ticker.last
            funding = funding_rates.get(symbol)
            evaluation["funding_rate"] = funding
            evaluation["funding_rate_pct"] = (
                round(funding * 100, 5) if funding is not None else None
            )
            # Researched funding guard: no crowded-side entries.
            if evaluation["is_signal"] and funding is not None:
                if evaluation["direction"] == "long" and funding > FUNDING_GUARD:
                    evaluation["is_signal"] = False
                    evaluation["reasons_failed"].append(
                        "funding guard: crowded longs (funding above +0.10%/interval)"
                    )
                elif evaluation["direction"] == "short" and funding < -FUNDING_GUARD:
                    evaluation["is_signal"] = False
                    evaluation["reasons_failed"].append(
                        "funding guard: crowded shorts (funding below -0.10%/interval)"
                    )
            if evaluation["is_signal"]:
                evaluation = add_futures_economics(
                    evaluation, args.account, args.risk_pct, funding
                )
                if not evaluation["economics"]["cost_clearance_ok"]:
                    evaluation["is_signal"] = False
                    evaluation["reasons_failed"].append(
                        "target does not clear estimated fees/funding/slippage"
                    )
            evaluations.append(evaluation)

    candidates = [e for e in evaluations if e["is_signal"]]
    candidates.sort(key=lambda x: x["score"], reverse=True)
    signal_ts = max((e.get("signal_ts") or 0 for e in evaluations), default=0)
    open_positions = load_open_paper_positions(
        getattr(args, "paper_file", None), signal_ts
    )
    signals, capped = select_futures_signals(
        candidates[: args.max_signals * 4], open_positions
    )
    signals = signals[: args.max_signals]

    watchlist = [e for e in evaluations if not e["is_signal"]]
    watchlist.sort(key=lambda x: (len(x["reasons_failed"]), -x["score"]))

    btc_long = next(
        (e for e in evaluations if e["symbol"] == "BTCUSDT" and e["direction"] == "long"),
        {},
    )
    btc_short = next(
        (e for e in evaluations if e["symbol"] == "BTCUSDT" and e["direction"] == "short"),
        {},
    )
    if btc_long.get("btc_regime_ok"):
        btc_regime = "up"
    elif btc_short.get("btc_regime_down"):
        btc_regime = "down"
    else:
        btc_regime = "neutral"
    valid_evals = [
        e for e in evaluations if "ema20" in e and e["direction"] == "long"
    ]
    market_context = {
        "btc_close_4h": btc_long.get("close"),
        "btc_ema20_4h": btc_long.get("ema20"),
        "btc_ema50_4h": btc_long.get("ema50"),
        "btc_regime": btc_regime,
        "btc_regime_ok": btc_long.get("btc_regime_ok"),
        "btc_return_7d_pct": btc_long.get("return_7d_pct"),
        "universe_above_ema20_pct": round(
            sum(1 for e in valid_evals if e["close"] > e["ema20"]) / len(valid_evals) * 100, 1
        ) if valid_evals else None,
        "universe_above_ema50_pct": round(
            sum(1 for e in valid_evals if e["close"] > e["ema50"]) / len(valid_evals) * 100, 1
        ) if valid_evals else None,
        "median_relative_strength_7d_pp": round(
            statistics.median(e["relative_strength_7d_pp"] for e in valid_evals), 2
        ) if valid_evals else None,
        "open_paper_positions_before_scan": len(open_positions),
    }

    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": "F1 symmetric futures long/short (paper forward test)",
        "strategy_status": (
            "Paper only: F1 failed the full live gate in research "
            "(252 trades, PF 1.128, +0.067R; validation PF 1.273). "
            "Review after 50 closed paper signals or 8 weeks."
        ),
        "market_context": market_context,
        "requested_source": args.source,
        "actual_data_source": actual_source,
        "market": "Bybit USDT perpetual futures (verify pair/price/funding on Bybit before acting)",
        "timeframe": "4H closed candles; intended holding period 1-4 days",
        "universe_scanned": len(candles_by_symbol),
        "warnings": warnings,
        "signals": signals,
        "capped_by_correlation_limits": capped,
        "watchlist_closest_to_qualifying": watchlist[:10],
        "risk_rules": {
            "long_and_short_futures": True,
            "paper_only_no_order_placement": True,
            "default_risk_per_trade_pct": args.risk_pct,
            "max_concurrent_positions": 4,
            "max_per_direction": 2,
            "max_notional_per_coin_pct_of_account": 25,
            "time_stop_days": 4,
            "do_not_chase_beyond": "max_chase_price on each signal (direction-aware)",
            "cost_assumption_bps_per_side": FUTURES_COST_BPS_PER_SIDE,
            "funding_guard_pct_per_interval": FUNDING_GUARD * 100,
        },
        "live_data_differences": [
            "Research used Binance Vision spot 4H proxy candles and Binance perp funding history; live scan uses Bybit linear perpetual data first.",
            "When Bybit public API is unreachable (HTTP 403 from this machine), OKX USDT perpetual swap candles/funding are used and labelled okx-fallback; prices and funding differ from Bybit.",
            "Live universe is the top liquid USDT perpetuals by 24h turnover (fallback restricted to established pairs), not the fixed 24-pair research universe.",
            "Open-interest / long-short-ratio data is not used: F1 research did not include it, so no untested gate was added.",
            "Paper-journal caps count unexpired open paper signals; exits are graded in the journal, and the researched 2-day post-exit cooldown applies once an exit is recorded.",
        ],
        "disclaimer": "Research signal only; not financial advice and not a guarantee of profit.",
    }

    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.paper_file and signals:
        append_paper_signals(Path(args.paper_file), signals, actual_source)
    return report


def append_paper_signals(path: Path, signals: list[dict], source: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: list[dict] = []
    if path.exists() and path.read_text(encoding="utf-8").strip():
        existing = json.loads(path.read_text(encoding="utf-8"))
    seen = {
        (row.get("symbol"), row.get("signal_ts"), row.get("direction", "long"))
        for row in existing
    }
    for signal in signals:
        key = (signal["symbol"], signal["signal_ts"], signal.get("direction", "long"))
        if key not in seen:
            row = dict(signal)
            row["paper_status"] = "open"
            row["data_source_at_signal"] = source
            existing.append(row)
    path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")


def print_scan(report: dict) -> None:
    print(f"Generated: {report['generated_at']}")
    print(f"Data source: {report['actual_data_source']} | Universe scanned: {report['universe_scanned']}")
    for warning in report["warnings"]:
        print(f"WARNING: {warning}")
    context = report.get("market_context", {})
    regime_label = context.get("btc_regime") or (
        "up" if context.get("btc_regime_ok") else "not up"
    )
    print(
        "Market context: "
        f"BTC regime {str(regime_label).upper()} | "
        f"BTC 7d {context.get('btc_return_7d_pct')}% | "
        f"universe above EMA20 {context.get('universe_above_ema20_pct')}% | "
        f"above EMA50 {context.get('universe_above_ema50_pct')}%"
    )
    print()
    if not report["signals"]:
        print("NO PAPER SIGNAL PASSED ALL GATES. The correct trade is no trade / wait.")
    for signal in report["signals"]:
        size = signal["position_size"]
        direction_label = signal.get("direction", "long").upper()
        print(f"{direction_label} PAPER SIGNAL: {signal['symbol']}  score {signal['score']}/100")
        print(f"  Signal candle closed: {signal['signal_time']}")
        print(f"  Entry zone: {format_price(signal['entry_zone_low'])} - {format_price(signal['entry_zone_high'])} USDT")
        chase_word = "above" if signal.get("direction", "long") == "long" else "below"
        print(f"  Do not chase {chase_word}: {format_price(signal['max_chase_price'])} USDT")
        print(f"  Stop loss: {format_price(signal['stop_loss'])} USDT ({signal['risk_pct']:.2f}% from planned entry)")
        print(f"  TP1 (+1R): {format_price(signal['take_profit_1'])} USDT")
        print(f"  TP2 (+2R): {format_price(signal['take_profit_2'])} USDT")
        print(f"  Time stop / expiry: {signal['expiry_time']}")
        print(
            f"  Size example on ${size['account_usdt_assumed']:,.0f}: "
            f"{size['quantity']:.6g} coins (~${size['notional_usdt']:,.2f}), "
            f"risk at stop ~${size['risk_usdt_at_stop']:,.2f}"
        )
        print(
            f"  Why: RS7d {signal['relative_strength_7d_pp']:+.2f}pp vs BTC, "
            f"RSI {signal['rsi14']:.1f}, volume {signal['volume_ratio']:.2f}x, "
            f"{abs(signal['distance_below_10d_high_pct']):.2f}% below 10d high"
        )
        print(f"  Funding: {signal.get('funding_rate_pct')}% per interval")
        econ = signal.get("economics")
        if econ:
            for label, key in (("TP1", "tp1_move"), ("TP2", "tp2_move")):
                mv = econ[key]
                print(
                    f"  {label} move: {mv['points']:+.6g} points ({mv['pct']:+.2f}%, "
                    f"{mv['atr_multiple']:+.2f} ATR, {mv['r_multiple']:+.2f}R)"
                )
            print(
                f"  Est. costs: fees ${econ['estimated_fees_usdt']:.2f} + "
                f"slippage/spread ${econ['estimated_slippage_spread_usdt']:.2f} + "
                f"funding ${econ['estimated_funding_cost_usdt']} "
                f"(assumed {econ['funding_settlements_assumed']} settlements)"
            )
            print(
                f"  Net at TP1: ${econ['tp1_net']['net_pnl_usdt']:.2f} "
                f"({econ['tp1_net']['net_r']:+.2f}R) | Net at TP2: "
                f"${econ['tp2_net']['net_pnl_usdt']:.2f} ({econ['tp2_net']['net_r']:+.2f}R)"
            )
        if signal.get("funding_warning"):
            print(f"  WARNING: {signal['funding_warning']}")
        print()
    print("Closest watchlist (NOT signals):")
    for item in report["watchlist_closest_to_qualifying"][:5]:
        print(
            f"- {item['symbol']} {item.get('direction', 'long')}: "
            f"score {item.get('score', 0):.1f}, "
            f"failed: {'; '.join(item['reasons_failed']) or 'none'}"
        )
    print("\nVerify the pair, live price and spread on Bybit. Paper-trade first.")


# ---------------------------------------------------------------------------
# Historical backtest (Binance Vision spot archives as a price-history proxy)
# ---------------------------------------------------------------------------

def month_range(start: str, end: str) -> list[str]:
    start_dt = datetime.strptime(start, "%Y-%m")
    end_dt = datetime.strptime(end, "%Y-%m")
    out = []
    current = start_dt
    while current <= end_dt:
        out.append(current.strftime("%Y-%m"))
        year = current.year + (1 if current.month == 12 else 0)
        month = 1 if current.month == 12 else current.month + 1
        current = current.replace(year=year, month=month)
    return out


def download_binance_month(symbol: str, month: str, cache_dir: Path) -> list[Candle]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"{symbol}-4h-{month}.zip"
    if cache_file.exists():
        payload = cache_file.read_bytes()
    else:
        url = (
            "https://data.binance.vision/data/spot/monthly/klines/"
            f"{symbol}/4h/{symbol}-4h-{month}.zip"
        )
        try:
            payload = fetch_bytes(url)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return []  # pair not listed yet / month unavailable
            raise
        cache_file.write_bytes(payload)

    candles: list[Candle] = []
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        name = archive.namelist()[0]
        text = archive.read(name).decode("utf-8")
    for row in csv.reader(io.StringIO(text)):
        if not row or not row[0].isdigit():
            continue
        ts = int(row[0])
        if ts > 10**15:  # newer archives use microseconds
            ts //= 1000
        candles.append(
            Candle(
                ts=ts,
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
                quote_volume=float(row[7]),
            )
        )
    return candles


def load_backtest_candles(
    symbols: list[str], start: str, end: str, cache_dir: Path
) -> dict[str, list[Candle]]:
    months = month_range(start, end)
    jobs = [(symbol, month) for symbol in symbols for month in months]

    def one(job: tuple[str, str]) -> tuple[str, list[Candle]]:
        symbol, month = job
        return symbol, download_binance_month(symbol, month, cache_dir)

    grouped: dict[str, list[Candle]] = {symbol: [] for symbol in symbols}
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(one, job) for job in jobs]
        for future in as_completed(futures):
            symbol, rows = future.result()
            grouped[symbol].extend(rows)
    for symbol in grouped:
        unique = {c.ts: c for c in grouped[symbol]}
        grouped[symbol] = [unique[ts] for ts in sorted(unique)]
    return grouped


@dataclass
class Position:
    symbol: str
    signal_ts: int
    entry_ts: int
    entry_price: float
    stop_loss: float
    take_profit: float
    quantity: float
    planned_risk_usdt: float
    score: float
    take_profit_1: float = 0.0
    bars_held: int = 0
    tp1_done: bool = False
    realised_pnl_usdt: float = 0.0


def run_backtest(
    candles_by_symbol: dict[str, list[Candle]],
    cost_bps: float = 15.0,
    starting_equity: float = 10_000.0,
    risk_pct: float = 0.5,
    max_positions: int = 4,
    min_score: float = 0.0,
    exit_mode: str = "full_tp2",
    evaluator=None,
    min_reward_risk: float = 1.70,
) -> dict:
    """Portfolio simulation.

    - Signal at a closed 4H candle; entry at the next candle open.
    - Skip if the next open gaps above the signal's max-chase price.
    - Fixed SL and +2R TP from the signal; if both are touched in one bar,
      the stop is assumed to fill first (pessimistic).
    - Exit at the close after 24 bars (4 days) if neither level is hit.
    - cost_bps is charged adversely on entry and on exit
      (default 15 bps = 0.10% fee + 0.05% slippage assumption).
    """
    cost = cost_bps / 10_000.0
    btc_candles = candles_by_symbol["BTCUSDT"]
    btc_ind = indicators(btc_candles)
    btc_index = {c.ts: i for i, c in enumerate(btc_candles)}
    ind_by_symbol = {s: indicators(rows) for s, rows in candles_by_symbol.items()}
    index_by_symbol = {
        s: {c.ts: i for i, c in enumerate(rows)} for s, rows in candles_by_symbol.items()
    }
    timeline = sorted({c.ts for rows in candles_by_symbol.values() for c in rows})

    equity = starting_equity
    equity_curve: list[tuple[int, float]] = []
    positions: list[Position] = []
    pending: list[dict] = []  # signals waiting for next-bar entry
    cooldown_until: dict[str, int] = {}
    trades: list[dict] = []
    skipped_gap = 0
    skipped_capacity = 0

    for ts in timeline:
        # 1) Enter pending signals at this bar's open.
        still_pending: list[dict] = []
        for signal in pending:
            if signal["entry_ts"] != ts:
                still_pending.append(signal)
                continue
            symbol = signal["symbol"]
            idx = index_by_symbol[symbol].get(ts)
            if idx is None:
                continue
            bar = candles_by_symbol[symbol][idx]
            if bar.open > signal["max_chase_price"]:
                skipped_gap += 1
                continue
            if len(positions) >= max_positions or any(p.symbol == symbol for p in positions):
                skipped_capacity += 1
                continue
            entry_price = bar.open * (1.0 + cost)
            risk_per_unit = entry_price - signal["stop_loss"]
            reward = signal["take_profit_2"] - entry_price
            if risk_per_unit <= 0 or reward / risk_per_unit < min_reward_risk:
                skipped_gap += 1
                continue
            planned_risk = equity * risk_pct / 100.0
            quantity = planned_risk / risk_per_unit
            max_notional = equity * 0.25
            if quantity * entry_price > max_notional:
                quantity = max_notional / entry_price
                planned_risk = quantity * risk_per_unit
            positions.append(
                Position(
                    symbol=symbol,
                    signal_ts=signal["signal_ts"],
                    entry_ts=ts,
                    entry_price=entry_price,
                    stop_loss=signal["stop_loss"],
                    take_profit=signal["take_profit_2"],
                    quantity=quantity,
                    planned_risk_usdt=planned_risk,
                    score=signal["score"],
                    take_profit_1=signal.get("take_profit_1", signal["take_profit_2"]),
                )
            )
        pending = still_pending

        # 2) Check exits on this bar, including the entry bar.
        remaining: list[Position] = []
        for position in positions:
            idx = index_by_symbol[position.symbol].get(ts)
            if idx is None or ts < position.entry_ts:
                remaining.append(position)
                continue
            bar = candles_by_symbol[position.symbol][idx]
            position.bars_held += 1
            exit_price: Optional[float] = None
            reason: Optional[str] = None

            # Optional scale-out research mode: sell half at +1R, move the
            # remaining stop to entry, then aim for +2R / time stop.
            if (
                exit_mode == "partial_tp1_breakeven"
                and not position.tp1_done
                and bar.low > position.stop_loss
                and bar.high >= position.take_profit_1
            ):
                half_quantity = position.quantity / 2.0
                tp1_exit = position.take_profit_1 * (1.0 - cost)
                partial_pnl = (tp1_exit - position.entry_price) * half_quantity
                position.realised_pnl_usdt += partial_pnl
                equity += partial_pnl
                position.quantity = half_quantity
                position.stop_loss = position.entry_price
                position.tp1_done = True

            if bar.low <= position.stop_loss:
                exit_price = position.stop_loss * (1.0 - cost)
                reason = "breakeven_after_tp1" if position.tp1_done else "stop_loss"
            elif bar.high >= position.take_profit:
                exit_price = position.take_profit * (1.0 - cost)
                reason = "take_profit_2r_after_tp1" if position.tp1_done else "take_profit_2r"
            elif position.bars_held >= 24:
                exit_price = bar.close * (1.0 - cost)
                reason = "time_stop_4d_after_tp1" if position.tp1_done else "time_stop_4d"

            if exit_price is None:
                remaining.append(position)
                continue

            pnl = position.realised_pnl_usdt + (exit_price - position.entry_price) * position.quantity
            equity += (exit_price - position.entry_price) * position.quantity
            r_multiple = pnl / position.planned_risk_usdt if position.planned_risk_usdt else 0.0
            trades.append(
                {
                    "symbol": position.symbol,
                    "signal_time": utc_iso(position.signal_ts),
                    "entry_time": utc_iso(position.entry_ts),
                    "exit_time": utc_iso(bar.close_ts),
                    "exit_ts": bar.close_ts,
                    "entry_price": position.entry_price,
                    "exit_price": exit_price,
                    "stop_loss": position.stop_loss,
                    "take_profit": position.take_profit,
                    "score": position.score,
                    "bars_held": position.bars_held,
                    "days_held": round(position.bars_held / 6.0, 2),
                    "exit_reason": reason,
                    "pnl_usdt": pnl,
                    "r_multiple": r_multiple,
                    "equity_after": equity,
                }
            )
            cooldown_until[position.symbol] = ts + 12 * BAR_MS  # 2 days
        positions = remaining
        equity_curve.append((ts, equity))

        # 3) Generate new signals at this bar's close.
        candidates: list[dict] = []
        for symbol, rows in candles_by_symbol.items():
            idx = index_by_symbol[symbol].get(ts)
            if idx is None:
                continue
            if any(p.symbol == symbol for p in positions):
                continue
            if cooldown_until.get(symbol, 0) > ts:
                continue
            if evaluator is None:
                evaluation = evaluate_signal(
                    symbol,
                    rows,
                    ind_by_symbol[symbol],
                    idx,
                    btc_candles,
                    btc_ind,
                    btc_index,
                    min_score=min_score,
                )
            else:
                evaluation = evaluator(
                    symbol, rows, ind_by_symbol[symbol], idx, btc_candles, btc_ind, btc_index
                )
            if evaluation["is_signal"]:
                evaluation["entry_ts"] = ts + BAR_MS
                candidates.append(evaluation)
        candidates.sort(key=lambda x: x["score"], reverse=True)
        # Reserve capacity for the strongest candidates only.
        slots = max(0, max_positions - len(positions) - len(pending))
        pending.extend(candidates[:slots])
        skipped_capacity += max(0, len(candidates) - slots)

    return {
        "trades": trades,
        "equity_curve": equity_curve,
        "final_equity": equity,
        "skipped_gap_or_reward_risk": skipped_gap,
        "skipped_capacity": skipped_capacity,
        "open_positions_at_end": len(positions),
    }


def summarise_trades(trades: list[dict], starting_equity: float = 10_000.0) -> dict:
    if not trades:
        return {"trades": 0}
    wins = [t for t in trades if t["pnl_usdt"] > 0]
    losses = [t for t in trades if t["pnl_usdt"] <= 0]
    gross_profit = sum(t["pnl_usdt"] for t in wins)
    gross_loss = abs(sum(t["pnl_usdt"] for t in losses))
    equity = starting_equity
    peak = starting_equity
    max_drawdown_pct = 0.0
    for trade in sorted(trades, key=lambda x: x["exit_ts"]):
        equity += trade["pnl_usdt"]
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown_pct = max(max_drawdown_pct, (peak - equity) / peak * 100.0)
    r_values = [t["r_multiple"] for t in trades]
    return {
        "trades": len(trades),
        "win_rate_pct": round(len(wins) / len(trades) * 100.0, 2),
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else None,
        "expectancy_r": round(statistics.mean(r_values), 4),
        "median_r": round(statistics.median(r_values), 4),
        "total_r": round(sum(r_values), 2),
        "net_pnl_usdt": round(sum(t["pnl_usdt"] for t in trades), 2),
        "return_on_starting_equity_pct": round(
            sum(t["pnl_usdt"] for t in trades) / starting_equity * 100.0, 2
        ),
        "max_drawdown_realised_equity_pct": round(max_drawdown_pct, 2),
        "average_days_held": round(statistics.mean(t["days_held"] for t in trades), 2),
        "exit_reasons": {
            reason: sum(1 for t in trades if t["exit_reason"] == reason)
            for reason in sorted({t["exit_reason"] for t in trades})
        },
    }


def backtest(args: argparse.Namespace) -> dict:
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] or BACKTEST_SYMBOLS
    candles = load_backtest_candles(symbols, args.start, args.end, Path(args.cache_dir))
    coverage = {symbol: len(rows) for symbol, rows in candles.items()}
    result = run_backtest(
        candles,
        cost_bps=args.cost_bps,
        min_score=getattr(args, "min_score", 0.0),
        exit_mode=getattr(args, "exit_mode", "full_tp2"),
    )
    zero_cost = run_backtest(
        candles,
        cost_bps=0.0,
        min_score=getattr(args, "min_score", 0.0),
        exit_mode=getattr(args, "exit_mode", "full_tp2"),
    )
    trades = result["trades"]

    by_year: dict[str, dict] = {}
    for year in sorted({t["exit_time"][:4] for t in trades}):
        by_year[year] = summarise_trades([t for t in trades if t["exit_time"].startswith(year)])
    by_symbol: dict[str, dict] = {}
    for symbol in sorted({t["symbol"] for t in trades}):
        by_symbol[symbol] = summarise_trades([t for t in trades if t["symbol"] == symbol])

    development = [t for t in trades if t["exit_time"][:4] in ("2023", "2024")]
    validation = [t for t in trades if t["exit_time"][:4] in ("2025", "2026")]

    report = {
        "strategy": "Ayomide's Bybit Signal Bot v1.1 candidate: v1 rules plus score >= 50 (see docs/STRATEGY.md)",
        "historical_data": (
            "Binance Vision spot 4H archives used as a price-history proxy because "
            "Bybit's public API is country-blocked from the build machine. "
            "Live scanner tries Bybit first."
        ),
        "period": f"{args.start} to {args.end} (complete months)",
        "symbols": symbols,
        "candle_coverage": coverage,
        "assumptions": {
            "starting_equity_usdt": 10_000,
            "risk_per_trade_pct": 0.5,
            "max_concurrent_positions": 4,
            "max_notional_per_coin_pct_of_equity": 25,
            "cost_bps_each_side": args.cost_bps,
            "min_score": getattr(args, "min_score", 0.0),
            "exit_mode": getattr(args, "exit_mode", "full_tp2"),
            "entry": "next 4H open after signal close; skip if above max chase",
            "exit": "SL before TP if both touched in a bar; otherwise TP at +2R or 4-day time stop (partial mode sells half at +1R and moves stop to entry)",
            "cooldown_after_exit_days": 2,
        },
        "overall": summarise_trades(trades),
        "development_2023_2024": summarise_trades(development),
        "validation_2025_2026": summarise_trades(validation),
        "zero_cost_diagnostic": summarise_trades(zero_cost["trades"]),
        "by_year": by_year,
        "by_symbol": by_symbol,
        "skipped_gap_or_reward_risk": result["skipped_gap_or_reward_risk"],
        "skipped_capacity": result["skipped_capacity"],
        "open_positions_at_end": result["open_positions_at_end"],
        "gate": {
            "required": ">=100 trades, profit factor >=1.25, expectancy >=+0.10R, validation period positive, realised max drawdown <15%",
        },
        "trades": trades,
    }
    overall = report["overall"]
    validation_summary = report["validation_2025_2026"]
    passed = bool(
        overall.get("trades", 0) >= 100
        and (overall.get("profit_factor") or 0) >= 1.25
        and overall.get("expectancy_r", 0) >= 0.10
        and validation_summary.get("expectancy_r", 0) > 0
        and overall.get("max_drawdown_realised_equity_pct", 999) < 15
    )
    report["gate"]["passed"] = passed
    report["gate"]["decision"] = (
        "Paper forward-test only; still no live-money guarantee."
        if passed
        else "FAIL: do not trade this version with real money. Paper/research only."
    )

    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def print_backtest(report: dict) -> None:
    print(f"Period: {report['period']}")
    print(f"Data: {report['historical_data']}")
    for label in ("overall", "development_2023_2024", "validation_2025_2026", "zero_cost_diagnostic"):
        s = report[label]
        print(
            f"{label}: trades={s.get('trades', 0)} win%={s.get('win_rate_pct')} "
            f"PF={s.get('profit_factor')} expectancy={s.get('expectancy_r')}R "
            f"total={s.get('total_r')}R return={s.get('return_on_starting_equity_pct')}% "
            f"maxDD={s.get('max_drawdown_realised_equity_pct')}% exits={s.get('exit_reasons')}"
        )
    print("By year:")
    for year, s in report["by_year"].items():
        print(
            f"  {year}: trades={s.get('trades', 0)} win%={s.get('win_rate_pct')} "
            f"PF={s.get('profit_factor')} expectancy={s.get('expectancy_r')}R total={s.get('total_r')}R"
        )
    print(f"Gate passed: {report['gate']['passed']} — {report['gate']['decision']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ayomide's paper-first Bybit crypto signal scanner (F1 futures long/short)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan_parser = sub.add_parser("scan", help="Scan liquid spot pairs for current signals")
    scan_parser.add_argument("--source", choices=["auto", "bybit", "okx"], default="auto")
    scan_parser.add_argument(
        "--strategy", choices=["f1", "v1"], default="f1",
        help="f1 = symmetric futures long/short paper scanner (default); "
             "v1 = retained spot long-only research scanner",
    )
    scan_parser.add_argument("--top", type=int, default=40)
    scan_parser.add_argument("--min-turnover", type=float, default=3_000_000)
    scan_parser.add_argument("--account", type=float, default=1000.0, help="Assumed account size in USDT for sizing examples")
    scan_parser.add_argument("--risk-pct", type=float, default=0.5)
    scan_parser.add_argument("--max-signals", type=int, default=4)
    scan_parser.add_argument("--min-score", type=float, default=50.0)
    scan_parser.add_argument("--output", default="signals/latest.json")
    scan_parser.add_argument("--paper-file", default="signals/paper_journal.json")

    bt_parser = sub.add_parser("backtest", help="Backtest the exact rules on historical 4H data")
    bt_parser.add_argument("--start", default="2023-01")
    bt_parser.add_argument("--end", default="2026-11")
    bt_parser.add_argument("--symbols", default=",".join(BACKTEST_SYMBOLS))
    bt_parser.add_argument("--cost-bps", type=float, default=15.0)
    bt_parser.add_argument("--min-score", type=float, default=50.0)
    bt_parser.add_argument(
        "--exit-mode",
        choices=["full_tp2", "partial_tp1_breakeven"],
        default="full_tp2",
    )
    bt_parser.add_argument("--cache-dir", default="data/cache")
    bt_parser.add_argument("--output", default="docs/backtest_results.json")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "scan":
            print_scan(scan(args))
        elif args.command == "backtest":
            print_backtest(backtest(args))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
