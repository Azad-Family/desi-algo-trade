"""Signal scoring — aggregate indicator signals into a weighted trade scorecard."""
from typing import Any, Dict, List, Tuple

SIGNAL_WEIGHTS = {
    "supertrend": 2.0,
    "ema_9_21_cross": 1.5,
    "macd": 1.5,
    "rsi": 1.0,
    "price_vs_200sma": 1.0,
    "ma_cross": 1.0,
    "di_signal": 1.5,
    "bollinger": 0.8,
    "volume": 1.0,
    "obv": 1.2,
    "trend_strength": 0.5,
    "candle_pattern": 0.8,
    "rsi_divergence": 1.5,
    "macd_momentum": 0.8,
    "weekly_trend": 0.8,
}


def compute_signal_scorecard(indicators: Dict[str, Any]) -> Dict[str, Any]:
    """Weighted signal scorecard producing a score from -100 (max bearish) to +100 (max bullish).

    Each signal has a weight. Bullish signals add weight, bearish subtract, neutral = 0.
    The raw score is normalized to -100..+100 range.
    """
    signals: List[Tuple[str, str, float]] = []

    def add(name, verdict):
        w = SIGNAL_WEIGHTS.get(name, 1.0)
        signals.append((name, verdict, w))

    st = indicators.get("supertrend_signal")
    if st:
        add("supertrend", st)

    ema_cross = indicators.get("ema_9_21_cross")
    if ema_cross:
        add("ema_9_21_cross", ema_cross)

    if indicators.get("above_200_sma") is not None:
        add("price_vs_200sma", "bullish" if indicators["above_200_sma"] else "bearish")

    if indicators.get("golden_cross") is not None:
        add("ma_cross", "bullish" if indicators["golden_cross"] else "bearish")

    rsi_sig = indicators.get("rsi_signal")
    if rsi_sig == "overbought":
        add("rsi", "bearish")
    elif rsi_sig == "oversold":
        add("rsi", "bullish")
    elif rsi_sig == "bullish_zone":
        add("rsi", "bullish")
    elif rsi_sig == "bearish_zone":
        add("rsi", "bearish")
    else:
        add("rsi", "neutral")

    div = indicators.get("rsi_divergence")
    if div == "bullish_divergence":
        add("rsi_divergence", "bullish")
    elif div == "bearish_divergence":
        add("rsi_divergence", "bearish")

    macd_co = indicators.get("macd_crossover")
    if macd_co:
        add("macd", macd_co)

    macd_mom = indicators.get("macd_momentum")
    if macd_mom and macd_co:
        if macd_mom == "expanding" and macd_co == "bullish":
            add("macd_momentum", "bullish")
        elif macd_mom == "expanding" and macd_co == "bearish":
            add("macd_momentum", "bearish")
        else:
            add("macd_momentum", "neutral")

    di_sig = indicators.get("di_signal")
    if di_sig:
        add("di_signal", di_sig)

    bb_pct_b = indicators.get("bb_pct_b")
    if bb_pct_b is not None:
        if bb_pct_b >= 95:
            add("bollinger", "bearish")
        elif bb_pct_b <= 5:
            add("bollinger", "bullish")
        elif bb_pct_b >= 80:
            add("bollinger", "bearish")
        elif bb_pct_b <= 20:
            add("bollinger", "bullish")
        else:
            add("bollinger", "neutral")

    vol_ratio = indicators.get("volume_ratio")
    if vol_ratio is not None:
        change_1d = indicators.get("change_1d", 0)
        if vol_ratio >= 1.5 and change_1d > 0:
            add("volume", "bullish")
        elif vol_ratio >= 1.5 and change_1d < 0:
            add("volume", "bearish")
        else:
            add("volume", "neutral")

    obv_sig = indicators.get("obv_signal")
    if obv_sig:
        add("obv", "bullish" if obv_sig == "accumulation" else "bearish")

    adx = indicators.get("adx_14")
    if adx is not None:
        add("trend_strength", "bullish" if adx > 25 else "neutral")

    cp = indicators.get("candle_pattern")
    if cp:
        if cp in ("hammer", "strong_bullish"):
            add("candle_pattern", "bullish")
        elif cp in ("shooting_star", "hanging_man", "strong_bearish"):
            add("candle_pattern", "bearish")
        else:
            add("candle_pattern", "neutral")

    wt = indicators.get("weekly_close_vs_open")
    if wt:
        add("weekly_trend", wt)

    bullish_w = sum(w for _, v, w in signals if v == "bullish")
    bearish_w = sum(w for _, v, w in signals if v == "bearish")
    total_w = sum(w for _, _, w in signals)

    bullish_count = sum(1 for _, v, _ in signals if v == "bullish")
    bearish_count = sum(1 for _, v, _ in signals if v == "bearish")
    neutral_count = sum(1 for _, v, _ in signals if v == "neutral")

    if total_w > 0:
        raw_score = ((bullish_w - bearish_w) / total_w) * 100
    else:
        raw_score = 0

    raw_score = max(-100, min(100, raw_score))

    if raw_score >= 30:
        net = "bullish"
    elif raw_score <= -30:
        net = "bearish"
    elif raw_score >= 10:
        net = "mildly_bullish"
    elif raw_score <= -10:
        net = "mildly_bearish"
    else:
        net = "neutral"

    return {
        "signals": [(n, v) for n, v, _ in signals],
        "bullish": bullish_count,
        "bearish": bearish_count,
        "neutral": neutral_count,
        "total": len(signals),
        "score": round(raw_score, 1),
        "net_bias": net,
    }
