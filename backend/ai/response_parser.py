"""Parse and validate AI responses — regex extraction, confidence scoring, and position sizing."""
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

HORIZON_DURATIONS = {
    "short_term": 14,
    "medium_term": 90,
    "long_term": 365,
}


def _validate_recommendation(data: dict, current_price: float) -> Optional[str]:
    """Sanity-check AI output. Returns error string if invalid, None if OK."""
    action = data.get("action")
    target = data.get("target_price", 0)
    stop = data.get("stop_loss", 0)

    if action not in ("BUY", "SELL", "SHORT", "HOLD"):
        return f"invalid action: {action}"

    if current_price <= 0:
        return None

    if action == "BUY":
        if target and target <= current_price:
            return f"BUY target ({target}) must be above current price ({current_price})"
        if stop and stop >= current_price:
            return f"BUY stop-loss ({stop}) must be below current price ({current_price})"
        if target and stop and target <= stop:
            return f"target ({target}) must be above stop-loss ({stop})"
        if target and (target / current_price) > 2.0:
            return f"target ({target}) is >100% above current price — unrealistic"
        if stop and (stop / current_price) < 0.5:
            return f"stop-loss ({stop}) is >50% below current price — unrealistic"

    if action in ("SELL", "SHORT"):
        if target and target >= current_price:
            return f"{action} target ({target}) must be below current price ({current_price})"
        if stop and stop <= current_price:
            return f"{action} stop-loss ({stop}) must be above current price ({current_price})"
        if target and stop and target >= stop:
            return f"{action} target ({target}) must be below stop-loss ({stop})"

    conf = data.get("confidence", 0)
    if not (0 <= conf <= 100):
        return f"confidence ({conf}) must be 0-100"

    return None


def _compute_quantity(current_price: float, max_trade_value: float,
                      risk_pct: float, stop_loss: float) -> int:
    """Calculate position size from risk parameters."""
    if current_price <= 0:
        return 1
    qty_by_value = int(max_trade_value / current_price) if current_price else 1
    if stop_loss and stop_loss > 0 and current_price > stop_loss:
        risk_per_share = current_price - stop_loss
        risk_budget = max_trade_value * (risk_pct / 100.0)
        qty_by_risk = int(risk_budget / risk_per_share) if risk_per_share > 0 else qty_by_value
        return max(1, min(qty_by_value, qty_by_risk))
    return max(1, min(qty_by_value, 50))


def _compute_holding_age_days(bought_at: str) -> int:
    """Days since position was opened."""
    try:
        buy_dt = datetime.fromisoformat(bought_at)
        if buy_dt.tzinfo is None:
            buy_dt = buy_dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - buy_dt).days
    except Exception:
        return 0


def parse_confidence(text_response: str) -> float:
    """Extract confidence score from AI text response."""
    match = re.search(r'confidence[^:]*?[:\s]*(\d+)', text_response.lower())
    if match:
        return float(match.group(1))
    return 65.0


def parse_trade_horizon(text_response: str) -> str:
    """Extract trade horizon from AI text response."""
    if re.search(r'(horizon|term)[^.]{0,30}(medium|1-3\s*month)', text_response.lower()):
        return "medium_term"
    if re.search(r'(horizon|term)[^.]{0,30}(long|3-12\s*month)', text_response.lower()):
        return "long_term"
    return "short_term"


def parse_analysis_signals(text_response: str) -> Dict[str, Any]:
    """Extract key signals (action, target, stop-loss, bias) from analysis text."""
    key_signals = {}

    buy_sell = re.search(r'\*\*1\.\s*VERDICT\*\*[^[]*\[(BUY|SHORT|SELL|HOLD)\]', text_response)
    if not buy_sell:
        buy_sell = re.search(r'\b(BUY|SHORT|SELL|HOLD)\b', text_response)
    if buy_sell:
        action_parsed = buy_sell.group(1)
        if action_parsed == "SELL":
            action_parsed = "SHORT"
        key_signals["action"] = action_parsed

    target_match = re.search(r'Target[:\s]*Rs\.?\s*([\d,.]+)', text_response)
    sl_match = re.search(r'Stop[- ]?Loss[:\s]*Rs\.?\s*([\d,.]+)', text_response)
    if target_match:
        key_signals["target_price"] = target_match.group(1).replace(",", "")
    if sl_match:
        key_signals["stop_loss"] = sl_match.group(1).replace(",", "")

    lower = text_response.lower()
    if re.search(r'score[:\s]*[+]?\d+.*bullish', lower):
        key_signals["technical_bias"] = "bullish"
    elif re.search(r'score[:\s]*[-]\d+.*bearish', lower):
        key_signals["technical_bias"] = "bearish"
    elif "bullish" in lower[:500]:
        key_signals["technical_bias"] = "bullish"
    elif "bearish" in lower[:500]:
        key_signals["technical_bias"] = "bearish"
    else:
        key_signals["technical_bias"] = "neutral"

    return key_signals
