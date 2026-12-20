import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bybit_signal_bot import (  # noqa: E402
    BAR_MS,
    Candle,
    add_position_size,
    ema_series,
    evaluate_signal,
    indicators,
    is_excluded_symbol,
    rsi_series,
)


def make_candles(start_price=100.0, drift=0.0015, bars=140, volume_growth=1.0, wave=0.0):
    candles = []
    price = start_price
    for i in range(bars):
        open_price = price
        step = drift + (wave if i % 2 == 0 else -wave)
        close = price * (1 + step)
        high = max(open_price, close) * 1.004
        low = min(open_price, close) * 0.996
        quote_volume = 1_000_000 * (volume_growth ** max(0, i - 100))
        candles.append(
            Candle(
                ts=i * BAR_MS,
                open=open_price,
                high=high,
                low=low,
                close=close,
                volume=quote_volume / close,
                quote_volume=quote_volume,
            )
        )
        price = close
    return candles


class StrategyTests(unittest.TestCase):
    def test_exclusions(self):
        self.assertTrue(is_excluded_symbol("USDCUSDT"))
        self.assertTrue(is_excluded_symbol("BTC3LUSDT"))
        self.assertFalse(is_excluded_symbol("SOLUSDT"))

    def test_indicators_are_ready(self):
        candles = make_candles()
        self.assertIsNotNone(ema_series([c.close for c in candles], 50)[-1])
        self.assertIsNotNone(rsi_series([c.close for c in candles])[-1])
        self.assertIsNotNone(indicators(candles).atr14[-1])

    def test_strong_relative_strength_can_signal(self):
        btc = make_candles(100, drift=0.0007, wave=0.002)
        coin = make_candles(10, drift=0.0022, volume_growth=1.04, wave=0.008)
        result = evaluate_signal(
            "SOLUSDT",
            coin,
            indicators(coin),
            len(coin) - 1,
            btc,
            indicators(btc),
            {c.ts: i for i, c in enumerate(btc)},
        )
        self.assertTrue(result["is_signal"], result["reasons_failed"])
        self.assertAlmostEqual(
            result["take_profit_2"] - result["entry_zone_low"],
            2 * (result["entry_zone_low"] - result["stop_loss"]),
        )

    def test_position_size_caps_notional(self):
        signal = {
            "entry_zone_low": 100.0,
            "stop_loss": 99.0,
        }
        sized = add_position_size(signal, account_usdt=1000, risk_pct=0.5)
        self.assertLessEqual(sized["position_size"]["notional_usdt"], 250.0)
        self.assertTrue(sized["position_size"]["capped_at_25pct_of_account"])


if __name__ == "__main__":
    unittest.main()


class FuturesF1Tests(unittest.TestCase):
    def test_strong_relative_weakness_can_short(self):
        from bybit_signal_bot import evaluate_short_signal

        btc = make_candles(100, drift=-0.0007, wave=0.002)
        coin = make_candles(10, drift=-0.0018, volume_growth=1.04, wave=0.012)
        result = evaluate_short_signal(
            "SOLUSDT", coin, indicators(coin), len(coin) - 1,
            btc, indicators(btc), {c.ts: i for i, c in enumerate(btc)},
        )
        self.assertTrue(result["is_signal"], result["reasons_failed"])
        self.assertEqual(result["direction"], "short")
        self.assertGreater(result["stop_loss"], result["close"])
        self.assertLess(result["take_profit_2"], result["close"])
        self.assertAlmostEqual(
            result["close"] - result["take_profit_2"],
            2 * (result["stop_loss"] - result["close"]),
        )
        # Direction-aware chase: shorts must not chase below max chase price.
        self.assertLess(result["max_chase_price"], result["close"])

    def test_futures_economics_points_and_net_costs(self):
        from bybit_signal_bot import add_futures_economics

        signal = {
            "symbol": "BTCUSDT", "direction": "long", "direction_sign": 1,
            "close": 50000.0, "stop_loss": 48000.0,
            "take_profit_1": 52000.0, "take_profit_2": 54000.0,
            "atr14": 1000.0,
        }
        sized = add_futures_economics(signal, 1000, 0.5, funding_rate=0.0001)
        econ = sized["economics"]
        self.assertEqual(econ["tp2_move"]["points"], 4000.0)
        self.assertAlmostEqual(econ["tp2_move"]["pct"], 8.0)
        self.assertAlmostEqual(econ["tp2_move"]["r_multiple"], 2.0)
        self.assertTrue(econ["cost_clearance_ok"])
        self.assertLess(econ["tp2_net"]["net_pnl_usdt"],
                        econ["tp2_net"]["gross_pnl_usdt"])
        self.assertLessEqual(sized["position_size"]["notional_usdt"], 250.0)

    def test_tiny_target_fails_cost_clearance(self):
        from bybit_signal_bot import add_futures_economics

        # 40-point BTC-style target: gross move far below round-trip costs.
        signal = {
            "symbol": "BTCUSDT", "direction": "long", "direction_sign": 1,
            "close": 50000.0, "stop_loss": 49980.0,
            "take_profit_1": 50020.0, "take_profit_2": 50040.0,
            "atr14": 100.0,
        }
        sized = add_futures_economics(signal, 1000, 0.5, funding_rate=0.0)
        self.assertFalse(sized["economics"]["cost_clearance_ok"])

    def test_correlation_caps(self):
        from bybit_signal_bot import select_futures_signals

        signals = [
            {"symbol": f"C{i}USDT", "direction": "long", "score": 90 - i}
            for i in range(4)
        ] + [
            {"symbol": f"S{i}USDT", "direction": "short", "score": 80 - i}
            for i in range(3)
        ]
        selected, rejected = select_futures_signals(signals, [])
        self.assertEqual(len(selected), 4)
        self.assertEqual(
            sum(1 for s in selected if s["direction"] == "long"), 2)
        self.assertEqual(
            sum(1 for s in selected if s["direction"] == "short"), 2)
        self.assertEqual(len(rejected), 3)
