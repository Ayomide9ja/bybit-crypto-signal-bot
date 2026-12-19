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
