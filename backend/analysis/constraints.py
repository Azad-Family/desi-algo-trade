"""Trade constraints — ATR-based target/stop-loss ranges per trade horizon."""
from typing import Any, Dict


def compute_trade_constraints(indicators: Dict[str, Any]) -> Dict[str, Any]:
    """ATR-based target/stop-loss ranges per trade horizon."""
    price = indicators.get("current_price", 0)
    atr = indicators.get("atr_14", 0)
    if not price or not atr:
        return {}

    return {
        "current_price": price,
        "atr_14": atr,
        "atr_pct": round(atr / price * 100, 2),
        "short_term": {
            "stop_loss_range": (round(price - 2 * atr, 2), round(price - 1 * atr, 2)),
            "target_range": (round(price + 1 * atr, 2), round(price + 3 * atr, 2)),
            "horizon": "1-2 weeks",
        },
        "medium_term": {
            "stop_loss_range": (round(price - 3 * atr, 2), round(price - 2 * atr, 2)),
            "target_range": (round(price + 3 * atr, 2), round(price + 6 * atr, 2)),
            "horizon": "1-3 months",
        },
        "long_term": {
            "stop_loss_range": (round(price - 5 * atr, 2), round(price - 3 * atr, 2)),
            "target_range": (round(price + 5 * atr, 2), round(price + 10 * atr, 2)),
            "horizon": "3-12 months",
        },
        "support_levels": sorted(
            [v for v in [
                indicators.get("sma_50"),
                indicators.get("sma_200"),
                indicators.get("bb_lower"),
                indicators.get("pivot_s1"),
                indicators.get("pivot_s2"),
                indicators.get("supertrend_level") if indicators.get("supertrend_signal") == "bullish" else None,
                indicators.get("fib_618") if indicators.get("fib_618") and indicators.get("fib_618") < price else None,
            ] if v is not None], reverse=True
        ),
        "resistance_levels": sorted(
            [v for v in [
                indicators.get("bb_upper"),
                indicators.get("high_52w"),
                indicators.get("pivot_r1"),
                indicators.get("pivot_r2"),
                indicators.get("supertrend_level") if indicators.get("supertrend_signal") == "bearish" else None,
                indicators.get("fib_382") if indicators.get("fib_382") and indicators.get("fib_382") > price else None,
            ] if v is not None]
        ),
    }
