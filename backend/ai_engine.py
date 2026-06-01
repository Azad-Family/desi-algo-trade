"""AI engine for stock analysis and trade recommendations using Google Gemini.

Uses Gemini models with Google Search grounding for real-time news
and market context. Technical indicators are computed locally from
Upstox historical data and injected into the prompt.

Model priority is configured via the GEMINI_MODEL_PRIORITY env var
(comma-separated). When a model hits a rate limit (429), the engine
automatically falls back to the next model in the list and applies a
cooldown before retrying the rate-limited model.
"""
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ai.model_manager import (
    _model_mgr,
    _get_model_priority,
    MODEL_COOLDOWN_SECONDS,
    get_active_model,
    get_available_models,
    get_preferred_model,
    set_preferred_model,
)
from ai.gemini_client import _get_gemini_client, _call_gemini
from ai.response_parser import (
    HORIZON_DURATIONS,
    _validate_recommendation,
    _compute_quantity,
    _compute_holding_age_days,
    parse_confidence,
    parse_trade_horizon,
    parse_analysis_signals,
)

logger = logging.getLogger(__name__)

from prompts import build_analysis_prompt, build_trade_signal_prompt, build_sell_signal_prompt


async def get_ai_stock_analysis(
    stock_symbol: str,
    stock_name: str,
    sector: str,
    analysis_type: str = "hybrid",
    technical_data: str = None
) -> Dict[str, Any]:
    """Analyze a stock using Gemini AI with real market data and search grounding."""
    client = _get_gemini_client()
    if not client:
        logger.error("Google Gemini API key not configured")
        return {
            "stock_symbol": stock_symbol,
            "analysis": "AI analysis not available - API key not configured",
            "confidence_score": 0.0,
            "analysis_type": analysis_type
        }

    try:
        from google.genai.types import GenerateContentConfig, GoogleSearch, Tool

        analysis_prompt = build_analysis_prompt(
            stock_symbol, stock_name, sector, analysis_type, technical_data or "",
        )

        config = GenerateContentConfig(
            tools=[Tool(google_search=GoogleSearch())],
            temperature=0.4,
        )

        response = _call_gemini(client, analysis_prompt, config)
        text_response = response.text

        confidence = min(parse_confidence(text_response), 100.0)
        trade_horizon = parse_trade_horizon(text_response)
        key_signals = parse_analysis_signals(text_response)

        return {
            "stock_symbol": stock_symbol,
            "analysis": text_response,
            "confidence_score": confidence,
            "analysis_type": analysis_type,
            "trade_horizon": trade_horizon,
            "key_signals": key_signals,
        }

    except Exception as e:
        logger.error(f"AI analysis error: {e}")
        return {
            "stock_symbol": stock_symbol,
            "analysis": f"Analysis failed: {str(e)}",
            "confidence_score": 0.0,
            "analysis_type": analysis_type
        }


async def generate_trade_recommendation(
    stock_symbol: str,
    stock_name: str,
    sector: str,
    technical_data: str = None,
    indicators_raw: Dict[str, Any] = None,
    max_trade_value: float = 100000.0,
    risk_per_trade_pct: float = 2.0,
) -> Optional[Dict[str, Any]]:
    """Generate a structured trade recommendation with trade horizon."""
    client = _get_gemini_client()
    if not client:
        logger.warning("Google Gemini API key not configured")
        return None

    current_price = indicators_raw.get("current_price", 0) if indicators_raw else 0

    try:
        from google.genai.types import GenerateContentConfig, GoogleSearch, Tool

        prompt = build_trade_signal_prompt(
            stock_symbol, stock_name, sector, current_price,
            technical_data or "", max_trade_value, risk_per_trade_pct,
        )

        config = GenerateContentConfig(
            tools=[Tool(google_search=GoogleSearch())],
            temperature=0.3,
        )

        response = _call_gemini(client, prompt, config)
        text_response = response.text

        json_match = re.search(r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}', text_response)
        if not json_match:
            logger.error(f"No JSON found in AI response for {stock_symbol}: {text_response[:200]}")
            return None

        data = json.loads(json_match.group())

        if data.get("action") == "SELL":
            data["action"] = "SHORT"
            data["product_type"] = "INTRADAY"

        if data.get("action") == "HOLD":
            logger.info(f"AI recommends HOLD for {stock_symbol} — skipping")
            return None

        ai_price = float(data.get("current_price", 0))
        effective_price = ai_price if ai_price > 0 else current_price

        validation_error = _validate_recommendation(data, effective_price)
        if validation_error:
            logger.warning(f"AI recommendation for {stock_symbol} failed validation: {validation_error}")
            return None

        target_price = float(data.get("target_price", 0))
        stop_loss_val = float(data.get("stop_loss", 0)) if data.get("stop_loss") else None

        action = data["action"]
        if action == "SHORT" and stop_loss_val and stop_loss_val > effective_price:
            risk_per_share = stop_loss_val - effective_price
            risk_budget = max_trade_value * (risk_per_trade_pct / 100.0)
            qty_by_value = int(max_trade_value / effective_price) if effective_price else 1
            qty_by_risk = int(risk_budget / risk_per_share) if risk_per_share > 0 else qty_by_value
            quantity = max(1, min(qty_by_value, qty_by_risk))
        else:
            quantity = _compute_quantity(effective_price, max_trade_value,
                                        risk_per_trade_pct, stop_loss_val or 0)

        product_type = "INTRADAY" if action == "SHORT" else data.get("product_type", "DELIVERY")

        return {
            "stock_symbol": stock_symbol,
            "stock_name": stock_name,
            "action": action,
            "product_type": product_type,
            "trade_horizon": data.get("trade_horizon", "short_term" if action == "SHORT" else "medium_term"),
            "horizon_rationale": data.get("horizon_rationale", ""),
            "target_price": target_price,
            "current_price": effective_price,
            "stop_loss": stop_loss_val,
            "quantity": quantity,
            "ai_reasoning": data.get("reasoning", "AI generated recommendation"),
            "confidence_score": float(data.get("confidence", 60)),
            "key_signals": data.get("key_signals", {}),
        }

    except json.JSONDecodeError as e:
        logger.error(f"JSON parse error for {stock_symbol}: {e}")
    except Exception as e:
        logger.error(f"Trade recommendation error for {stock_symbol}: {e}")

    return None


async def generate_portfolio_sell_signal(
    holding: Dict[str, Any],
    technical_data: str = None,
) -> Optional[Dict[str, Any]]:
    """Evaluate whether a portfolio holding should be sold."""
    client = _get_gemini_client()
    if not client:
        return None

    symbol = holding["stock_symbol"]
    name = holding.get("stock_name", symbol)
    sector = holding.get("sector", "Unknown")
    qty = holding.get("quantity", 0)
    avg_buy = holding.get("avg_buy_price", 0)
    current = holding.get("current_price", avg_buy)
    invested = holding.get("invested_value", avg_buy * qty)
    current_value = holding.get("current_value", current * qty)
    pnl = current_value - invested
    pnl_pct = (pnl / invested * 100) if invested > 0 else 0

    trade_horizon = holding.get("trade_horizon", "medium_term")
    target_price = holding.get("target_price")
    stop_loss = holding.get("stop_loss")
    bought_at = holding.get("bought_at")

    horizon_label = trade_horizon.replace("_", " ").title()
    horizon_max_days = HORIZON_DURATIONS.get(trade_horizon, 90)
    days_held = _compute_holding_age_days(bought_at) if bought_at else 0
    horizon_remaining = max(horizon_max_days - days_held, 0)
    horizon_expired = days_held > horizon_max_days

    try:
        from google.genai.types import GenerateContentConfig, GoogleSearch, Tool

        position_block = f"""
=== YOUR POSITION ===
Stock: {name} ({symbol}) — {sector}
Quantity: {qty} shares
Buy Price: Rs.{avg_buy:.2f}
Current Price: Rs.{current:.2f}
Invested: Rs.{invested:.2f}
Current Value: Rs.{current_value:.2f}
Unrealized P&L: Rs.{pnl:.2f} ({pnl_pct:+.2f}%)

=== TRADE PLAN ===
Original Trade Horizon: {horizon_label} ({horizon_max_days} days)
Days Held: {days_held}
Horizon Remaining: {horizon_remaining} days {"** EXPIRED **" if horizon_expired else ""}
Original Target Price: {"Rs." + f"{target_price:.2f}" if target_price else "Not set"}
Original Stop-Loss: {"Rs." + f"{stop_loss:.2f}" if stop_loss else "Not set"}
Target Hit: {"YES" if target_price and current >= target_price else "NO" if target_price else "N/A"}
Stop-Loss Hit: {"YES" if stop_loss and current <= stop_loss else "NO" if stop_loss else "N/A"}
"""

        prompt = build_sell_signal_prompt(
            symbol, position_block, technical_data or "", qty,
        )

        config = GenerateContentConfig(
            tools=[Tool(google_search=GoogleSearch())],
            temperature=0.3,
        )

        response = _call_gemini(client, prompt, config)
        text_response = response.text

        json_match = re.search(r'\{[\s\S]*\}', text_response)
        if json_match:
            data = json.loads(json_match.group())
            return {
                "stock_symbol": symbol,
                "stock_name": name,
                "action": data.get("action", "HOLD"),
                "urgency": data.get("urgency", "monitor"),
                "reasoning": data.get("reasoning", ""),
                "sell_quantity": int(data.get("sell_quantity", 0)),
                "revised_target": data.get("revised_target"),
                "revised_stop_loss": data.get("revised_stop_loss"),
                "confidence": float(data.get("confidence", 50)),
                "horizon_assessment": data.get("horizon_assessment", ""),
                "key_signals": data.get("key_signals", {}),
                "position_context": {
                    "avg_buy_price": avg_buy,
                    "current_price": current,
                    "pnl_percent": round(pnl_pct, 2),
                    "days_held": days_held,
                    "trade_horizon": trade_horizon,
                    "horizon_expired": horizon_expired,
                },
            }

    except Exception as e:
        logger.error(f"Portfolio sell signal error for {symbol}: {e}")

    return None
