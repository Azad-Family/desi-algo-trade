"""Tool declarations and execution for the agentic trading assistant.

Each tool maps to a backend capability (market data, technical analysis,
portfolio management, trade execution). The orchestrator selects which
tools to attach based on the frontend's request — keeping token usage low.
"""

import logging
import json
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

from google.genai import types as genai_types

from database import db
from trading import UpstoxClient, SYMBOL_OVERRIDES
from indicators import (
    compute_indicators,
    format_indicators_for_prompt,
    format_technical_numbers_for_ai,
)
from candle_cache import get_candles as get_candles_cached

logger = logging.getLogger(__name__)

_upstox = UpstoxClient()


# ---------------------------------------------------------------------------
# Tool Declarations (JSON Schema for Gemini function calling)
# ---------------------------------------------------------------------------

_ALL_DECLARATIONS = [
    genai_types.FunctionDeclaration(
        name="get_market_overview",
        description=(
            "Get current market context: Nifty 50, Bank Nifty, India VIX levels "
            "and day changes, market regime (bull/bear/sideways), advance/decline "
            "ratio, and sector performance rankings. Call this first when discussing "
            "market conditions or before making broad recommendations."
        ),
        parameters_json_schema={"type": "object", "properties": {}},
    ),
    genai_types.FunctionDeclaration(
        name="get_stock_quote",
        description=(
            "Get current live price, day change %, volume, and basic info for "
            "one or more stocks. Use for quick price checks."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "symbols": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Stock symbols, e.g. ['TCS', 'INFY', 'RELIANCE']",
                }
            },
            "required": ["symbols"],
        },
    ),
    genai_types.FunctionDeclaration(
        name="get_technical_analysis",
        description=(
            "Get full technical indicators for a stock: RSI, MACD, EMA crossovers, "
            "Bollinger Bands, Supertrend, pivot points, support/resistance levels, "
            "volume analysis, OBV, and a composite signal scorecard. "
            "Always call this before making any trade assessment."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "Stock symbol, e.g. 'TCS'",
                },
            },
            "required": ["symbol"],
        },
    ),
    genai_types.FunctionDeclaration(
        name="get_fundamentals",
        description=(
            "Get fundamental data for a stock: PE ratio, market cap, 52-week range, "
            "upcoming earnings dates, recent corporate actions (dividends, splits, bonuses). "
            "Use for value assessment or when checking for upcoming catalysts."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Stock symbol"},
            },
            "required": ["symbol"],
        },
    ),
    genai_types.FunctionDeclaration(
        name="get_correlated_peers",
        description=(
            "Get the most correlated stocks, their correlation coefficients, "
            "and whether peers confirm or diverge from the stock's move. "
            "Useful for understanding sector dynamics or pair trading ideas."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Stock symbol"},
            },
            "required": ["symbol"],
        },
    ),
    genai_types.FunctionDeclaration(
        name="run_screener",
        description=(
            "Run the technical screener across the entire stock universe to find "
            "top BUY and SHORT candidates based on composite technical scores. "
            "Returns a ranked list. Use when the user wants to discover opportunities."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "sector_filter": {
                    "type": "string",
                    "description": "Optional: filter by sector like 'IT', 'Banking', 'Pharma'",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max candidates to return (default 10)",
                },
            },
        },
    ),
    genai_types.FunctionDeclaration(
        name="get_portfolio",
        description=(
            "Get current portfolio holdings with quantities, buy prices, "
            "current values, and profit/loss for each position."
        ),
        parameters_json_schema={"type": "object", "properties": {}},
    ),
    genai_types.FunctionDeclaration(
        name="get_pending_trades",
        description=(
            "Get trade recommendations that are pending approval. "
            "Shows symbol, action (BUY/SELL/SHORT), price, quantity, and confidence."
        ),
        parameters_json_schema={"type": "object", "properties": {}},
    ),
    genai_types.FunctionDeclaration(
        name="search_web",
        description=(
            "Search the web for real-time information: breaking news, earnings results, "
            "corporate announcements, FII/DII activity, or any current market information. "
            "Use when you need up-to-date news or facts beyond the available data tools."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query, e.g. 'TCS Q4 2026 earnings results'",
                },
            },
            "required": ["query"],
        },
    ),
    genai_types.FunctionDeclaration(
        name="generate_trade_signal",
        description=(
            "Generate a precise trade recommendation with validated entry price, "
            "target, stop-loss, and quantity calculated from risk settings. "
            "Creates a pending recommendation the user can approve or reject. "
            "Only call after you have assessed the stock's technical setup."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Stock symbol"},
            },
            "required": ["symbol"],
        },
    ),
    genai_types.FunctionDeclaration(
        name="deep_research",
        description=(
            "Run a thorough 3-step AI research process: ANALYZE → VERIFY → SIGNAL. "
            "The most comprehensive analysis available, using market context, "
            "fundamentals, correlation data, and multi-step reasoning with "
            "confidence gating. Use for high-stakes decisions or when the user "
            "explicitly wants deep analysis."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Stock symbol"},
            },
            "required": ["symbol"],
        },
    ),
    genai_types.FunctionDeclaration(
        name="approve_trade",
        description=(
            "Approve a pending trade recommendation for execution. "
            "This places the order (real or simulated depending on trade mode)."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "Stock symbol to approve (e.g. 'TCS'), or 'ALL' to approve all pending",
                },
            },
            "required": ["symbol"],
        },
    ),
    genai_types.FunctionDeclaration(
        name="reject_trade",
        description=(
            "Reject a pending trade recommendation. "
            "The recommendation is marked as rejected and not executed."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "Stock symbol to reject (e.g. 'TCS'), or 'ALL' to reject all pending",
                },
            },
            "required": ["symbol"],
        },
    ),
    genai_types.FunctionDeclaration(
        name="scan_portfolio_sells",
        description=(
            "Scan all portfolio holdings for sell signals. Evaluates each holding "
            "against technical indicators and generates SELL recommendations "
            "where warranted."
        ),
        parameters_json_schema={"type": "object", "properties": {}},
    ),
]


# ---------------------------------------------------------------------------
# Tool Execution
# ---------------------------------------------------------------------------

async def execute_tool(name: str, args: dict) -> dict:
    """Execute a tool by name and return the result dict."""
    handler = _TOOL_HANDLERS.get(name)
    if not handler:
        return {"error": f"Unknown tool: {name}"}
    try:
        return await handler(**(args or {}))
    except Exception as e:
        logger.error(f"Tool {name} failed: {e}", exc_info=True)
        return {"error": f"Tool '{name}' failed: {str(e)}"}


# --- Data tools ---

async def _get_market_overview() -> dict:
    from market_context import get_market_context, format_market_context

    ctx = await get_market_context()
    if not ctx:
        return {"error": "Could not fetch market context — Upstox may be disconnected"}
    return {"summary": format_market_context(ctx), "data": ctx}


async def _get_stock_quote(symbols: list) -> dict:
    symbols = [s.strip().upper() for s in symbols]
    quotes = await _upstox.get_batch_quotes(symbols)
    results = []
    for sym in symbols:
        q = quotes.get(sym, {})
        stock = await db.stocks.find_one(
            {"symbol": sym}, {"_id": 0, "name": 1, "sector": 1}
        )
        results.append({
            "symbol": sym,
            "name": stock.get("name", sym) if stock else sym,
            "sector": stock.get("sector", "") if stock else "",
            "ltp": float(q.get("ltp", 0)) if q else 0,
            "change_percent": float(q.get("change_percent", 0)) if q else 0,
            "volume": int(q.get("volume", 0)) if q else 0,
        })
    return {"quotes": results}


async def _get_technical_analysis(symbol: str) -> dict:
    symbol = symbol.strip().upper()
    candles = await get_candles_cached(symbol, db, _upstox)
    if not candles:
        return {"error": f"No candle data available for {symbol}"}

    indicators = compute_indicators(candles)
    if not indicators:
        return {"error": f"Could not compute indicators for {symbol}"}

    full_block = format_indicators_for_prompt(indicators)
    numbers_block = format_technical_numbers_for_ai(indicators)
    technical_text = (
        f"{numbers_block}\n\n{full_block}" if numbers_block else full_block
    )
    return {
        "symbol": symbol,
        "technical_data": technical_text,
        "current_price": indicators.get("current_price"),
        "rsi": indicators.get("rsi_14"),
        "macd_histogram": indicators.get("macd_histogram"),
        "supertrend_signal": indicators.get("supertrend_signal"),
        "composite_score": indicators.get("composite_score"),
    }


async def _get_fundamentals(symbol: str) -> dict:
    symbol = symbol.strip().upper()
    from fundamentals import get_fundamentals as fetch_fund, format_fundamentals_for_prompt

    data = await fetch_fund(symbol)
    if not data:
        return {"symbol": symbol, "message": "No fundamental data available"}
    return {
        "symbol": symbol,
        "summary": format_fundamentals_for_prompt(data),
        "fundamentals": data,
    }


async def _get_correlated_peers(symbol: str) -> dict:
    symbol = symbol.strip().upper()
    from correlation import get_correlated_peers, format_correlation_for_prompt

    peers = await get_correlated_peers(symbol)
    if not peers:
        return {"symbol": symbol, "message": "No correlation data available"}
    return {
        "symbol": symbol,
        "summary": format_correlation_for_prompt(symbol, peers),
        "peers": peers,
    }


async def _run_screener(sector_filter: str = None, limit: int = 10) -> dict:
    query = {}
    if sector_filter:
        query["sector"] = {"$regex": sector_filter, "$options": "i"}
    stocks = await db.stocks.find(query, {"_id": 0}).to_list(500)

    results = []
    for stock in stocks:
        sym = stock["symbol"]
        try:
            candles = await get_candles_cached(sym, db, _upstox)
            if not candles:
                continue
            indicators = compute_indicators(candles)
            if not indicators:
                continue
            score = indicators.get("composite_score", 0)
            results.append({
                "symbol": sym,
                "name": stock.get("name", sym),
                "sector": stock.get("sector", ""),
                "current_price": indicators.get("current_price", 0),
                "composite_score": score,
                "rsi": indicators.get("rsi_14"),
                "supertrend_signal": indicators.get("supertrend_signal"),
                "trend": indicators.get("short_term_trend"),
            })
        except Exception as e:
            logger.warning(f"Screener skip {sym}: {e}")

    buy_candidates = sorted(
        [r for r in results if (r.get("composite_score") or 0) > 30],
        key=lambda x: x["composite_score"],
        reverse=True,
    )[:limit]

    short_candidates = sorted(
        [r for r in results if (r.get("composite_score") or 0) < -30],
        key=lambda x: x["composite_score"],
    )[:limit]

    return {
        "total_scanned": len(results),
        "buy_candidates": buy_candidates,
        "short_candidates": short_candidates,
    }


async def _get_portfolio() -> dict:
    mode = "sandbox" if _upstox.sandbox else "live"

    if mode == "live":
        from routes import _get_upstox_portfolio

        try:
            data = await _get_upstox_portfolio()
            holdings = data.get("holdings", [])
        except Exception as e:
            return {"error": f"Failed to fetch portfolio: {str(e)}"}
    else:
        holdings = await db.portfolio.find(
            {"trade_mode": mode}, {"_id": 0}
        ).to_list(100)
        if holdings:
            symbols = [h["stock_symbol"] for h in holdings]
            quotes = await _upstox.get_batch_quotes(symbols)
            for h in holdings:
                sym = h["stock_symbol"]
                q = quotes.get(sym, {})
                if q and q.get("ltp"):
                    h["current_price"] = float(q["ltp"])
                    h["current_value"] = h["quantity"] * h["current_price"]

    if not holdings:
        return {"trade_mode": mode, "holdings": [], "message": "Portfolio is empty"}

    total_invested = sum(h.get("invested_value", 0) for h in holdings)
    total_current = sum(h.get("current_value", 0) for h in holdings)
    total_pnl = total_current - total_invested

    formatted = []
    for h in holdings:
        invested = h.get("invested_value", 0)
        current = h.get("current_value", 0)
        pnl = current - invested
        pnl_pct = (pnl / invested * 100) if invested > 0 else 0
        formatted.append({
            "symbol": h.get("stock_symbol", ""),
            "name": h.get("stock_name", h.get("stock_symbol", "")),
            "quantity": h.get("quantity", 0),
            "avg_buy_price": round(h.get("avg_buy_price", 0), 2),
            "current_price": round(h.get("current_price", 0), 2),
            "invested_value": round(invested, 2),
            "current_value": round(current, 2),
            "pnl": round(pnl, 2),
            "pnl_percent": round(pnl_pct, 2),
            "trade_horizon": h.get("trade_horizon", ""),
            "target_price": h.get("target_price"),
            "stop_loss": h.get("stop_loss"),
        })

    return {
        "trade_mode": mode,
        "count": len(holdings),
        "total_invested": round(total_invested, 2),
        "total_current": round(total_current, 2),
        "total_pnl": round(total_pnl, 2),
        "total_pnl_percent": round(
            (total_pnl / total_invested * 100) if total_invested > 0 else 0, 2
        ),
        "holdings": formatted,
    }


async def _get_pending_trades() -> dict:
    recs = (
        await db.trade_recommendations.find({"status": "pending"}, {"_id": 0})
        .sort("created_at", -1)
        .to_list(50)
    )
    formatted = []
    for r in recs:
        formatted.append({
            "id": r["id"],
            "symbol": r["stock_symbol"],
            "name": r.get("stock_name", r["stock_symbol"]),
            "action": r["action"],
            "quantity": r["quantity"],
            "current_price": r.get("current_price", 0),
            "target_price": r.get("target_price", 0),
            "stop_loss": r.get("stop_loss"),
            "confidence": r.get("confidence_score", 0),
            "trade_horizon": r.get("trade_horizon", ""),
            "reasoning": (r.get("ai_reasoning", "") or "")[:200],
            "created_at": r.get("created_at", ""),
        })
    return {"count": len(formatted), "pending": formatted}


async def _search_web(query: str) -> dict:
    """Web search via a dedicated Gemini call with Google Search grounding."""
    from ai_engine import _get_gemini_client, FAST_MODEL

    client = _get_gemini_client()
    if not client:
        return {"error": "AI not configured"}

    config = genai_types.GenerateContentConfig(
        tools=[genai_types.Tool(google_search=genai_types.GoogleSearch())],
        temperature=0.3,
    )
    prompt = (
        f"Search for the latest information on: {query}\n\n"
        "Provide a concise summary of the most relevant and recent findings. "
        "Focus on facts, numbers, and actionable details."
    )
    try:
        response = client.models.generate_content(
            model=FAST_MODEL, contents=prompt, config=config,
        )
        return {"query": query, "results": response.text or "No results found"}
    except Exception as e:
        return {"query": query, "error": f"Search failed: {str(e)}"}


# --- Action tools ---

async def _generate_trade_signal(symbol: str) -> dict:
    symbol = symbol.strip().upper()
    stock = await db.stocks.find_one({"symbol": symbol}, {"_id": 0})
    if not stock:
        return {"error": f"{symbol} not found in stock universe"}

    candles = await get_candles_cached(symbol, db, _upstox)
    if not candles:
        return {"error": f"No candle data for {symbol}"}

    indicators = compute_indicators(candles)
    if not indicators:
        return {"error": f"Could not compute indicators for {symbol}"}

    full_block = format_indicators_for_prompt(indicators)
    numbers_block = format_technical_numbers_for_ai(indicators)
    technical_data = (
        f"{numbers_block}\n\n{full_block}" if numbers_block else full_block
    )

    settings = await db.settings.find_one({"id": "main_settings"}, {"_id": 0})
    max_val = settings.get("max_trade_value", 100000) if settings else 100000
    risk_pct = settings.get("risk_per_trade_percent", 2.0) if settings else 2.0

    from ai_engine import generate_trade_recommendation

    rec = await generate_trade_recommendation(
        stock_symbol=symbol,
        stock_name=stock.get("name", symbol),
        sector=stock.get("sector", "Unknown"),
        technical_data=technical_data,
        indicators_raw=indicators,
        max_trade_value=max_val,
        risk_per_trade_pct=risk_pct,
    )

    if not rec or rec.get("action") == "HOLD":
        return {
            "symbol": symbol,
            "action": "HOLD",
            "message": "No clear trade setup — the model recommends holding or waiting.",
        }

    from models import TradeRecommendation

    mode = "sandbox" if _upstox.sandbox else "live"
    trade_rec = TradeRecommendation(
        stock_symbol=rec["stock_symbol"],
        stock_name=rec["stock_name"],
        action=rec["action"],
        quantity=rec["quantity"],
        target_price=rec["target_price"],
        current_price=rec["current_price"],
        stop_loss=rec.get("stop_loss"),
        ai_reasoning=rec["ai_reasoning"],
        confidence_score=rec["confidence_score"],
        trade_horizon=rec.get("trade_horizon", "short_term"),
        horizon_rationale=rec.get("horizon_rationale"),
        key_signals=rec.get("key_signals", {}),
        product_type=rec.get("product_type", "DELIVERY"),
        trade_mode=mode,
    )
    await db.trade_recommendations.insert_one(trade_rec.model_dump())

    return {
        "rec_id": trade_rec.id,
        "symbol": symbol,
        "name": stock.get("name", symbol),
        "action": rec["action"],
        "quantity": rec["quantity"],
        "current_price": rec["current_price"],
        "target_price": rec["target_price"],
        "stop_loss": rec.get("stop_loss"),
        "confidence": rec["confidence_score"],
        "trade_horizon": rec.get("trade_horizon", "short_term"),
        "reasoning": rec["ai_reasoning"],
        "key_signals": rec.get("key_signals", {}),
    }


async def _deep_research(symbol: str) -> dict:
    symbol = symbol.strip().upper()
    stock = await db.stocks.find_one({"symbol": symbol}, {"_id": 0})
    if not stock:
        return {"error": f"{symbol} not found in stock universe"}

    from ai_engine import deep_research as run_deep_research

    result = await run_deep_research(
        stock_symbol=symbol,
        stock_name=stock.get("name", symbol),
        sector=stock.get("sector", "Unknown"),
    )
    if not result:
        return {"error": f"Deep research failed for {symbol}"}

    return {
        "symbol": symbol,
        "name": stock.get("name", symbol),
        "analysis": result.get("analysis", ""),
        "confidence": result.get("confidence_score", 0),
        "trade_horizon": result.get("trade_horizon", ""),
        "key_signals": result.get("key_signals", {}),
        "verification_notes": result.get("verification_notes", ""),
    }


async def _approve_trade(symbol: str) -> dict:
    symbol = symbol.strip().upper()

    if symbol == "ALL":
        pending = await db.trade_recommendations.find(
            {"status": "pending"}, {"_id": 0}
        ).to_list(50)
        if not pending:
            return {"message": "No pending recommendations to approve"}

        approved, failed = [], []
        for rec in pending:
            try:
                await _execute_single_approval(rec["id"])
                approved.append(rec["stock_symbol"])
            except Exception as e:
                failed.append({"symbol": rec["stock_symbol"], "error": str(e)})
        return {"approved": approved, "failed": failed}

    rec = await db.trade_recommendations.find_one(
        {"stock_symbol": symbol, "status": "pending"}, {"_id": 0}
    )
    if not rec:
        return {"error": f"No pending recommendation for {symbol}"}

    try:
        await _execute_single_approval(rec["id"])
        return {
            "symbol": symbol,
            "action": rec["action"],
            "quantity": rec["quantity"],
            "message": f"Approved {rec['action']} {symbol} x{rec['quantity']}",
        }
    except Exception as e:
        return {"error": f"Approval failed: {str(e)}"}


async def _reject_trade(symbol: str) -> dict:
    symbol = symbol.strip().upper()
    now = datetime.now(timezone.utc).isoformat()

    if symbol == "ALL":
        result = await db.trade_recommendations.update_many(
            {"status": "pending"},
            {"$set": {"status": "rejected", "updated_at": now}},
        )
        return {"rejected_count": result.modified_count}

    rec = await db.trade_recommendations.find_one(
        {"stock_symbol": symbol, "status": "pending"}, {"_id": 0}
    )
    if not rec:
        return {"error": f"No pending recommendation for {symbol}"}

    await db.trade_recommendations.update_one(
        {"id": rec["id"]},
        {"$set": {"status": "rejected", "updated_at": now}},
    )
    return {"symbol": symbol, "message": f"Rejected recommendation for {symbol}"}


async def _scan_portfolio_sells() -> dict:
    mode = "sandbox" if _upstox.sandbox else "live"

    if mode == "live":
        from routes import _get_upstox_portfolio

        try:
            data = await _get_upstox_portfolio()
            holdings = data.get("holdings", [])
        except Exception:
            holdings = []
    else:
        holdings = await db.portfolio.find(
            {"trade_mode": mode}, {"_id": 0}
        ).to_list(100)
        symbols = [h["stock_symbol"] for h in holdings]
        quotes = await _upstox.get_batch_quotes(symbols)
        for h in holdings:
            q = quotes.get(h["stock_symbol"], {})
            if q and q.get("ltp"):
                h["current_price"] = float(q["ltp"])
                h["current_value"] = h["quantity"] * h["current_price"]

    if not holdings:
        return {"message": "Portfolio is empty — nothing to scan"}

    from ai_engine import generate_portfolio_sell_signal
    import asyncio

    sell_signals, hold_signals = [], []

    for holding in holdings:
        try:
            sym = holding["stock_symbol"]
            candles = await get_candles_cached(sym, db, _upstox)
            technical_data = ""
            if candles:
                ind = compute_indicators(candles)
                if ind:
                    full = format_indicators_for_prompt(ind)
                    nums = format_technical_numbers_for_ai(ind)
                    technical_data = f"{nums}\n\n{full}" if nums else full

            signal = await generate_portfolio_sell_signal(
                holding, technical_data=technical_data
            )
            if signal and signal["action"] == "SELL" and signal.get("sell_quantity", 0) > 0:
                from models import TradeRecommendation

                sell_qty = min(signal["sell_quantity"], holding["quantity"])
                trade_rec = TradeRecommendation(
                    stock_symbol=sym,
                    stock_name=signal["stock_name"],
                    action="SELL",
                    quantity=sell_qty,
                    target_price=holding.get("current_price", 0),
                    current_price=holding.get("current_price", 0),
                    stop_loss=signal.get("revised_stop_loss"),
                    ai_reasoning=signal["reasoning"],
                    confidence_score=signal.get("confidence", 60),
                    trade_horizon=holding.get("trade_horizon", "medium_term"),
                    key_signals=signal.get("key_signals", {}),
                    trade_mode=mode,
                )
                await db.trade_recommendations.insert_one(trade_rec.model_dump())
                sell_signals.append({
                    "rec_id": trade_rec.id,
                    "symbol": sym,
                    "name": signal["stock_name"],
                    "action": "SELL",
                    "quantity": sell_qty,
                    "current_price": holding.get("current_price", 0),
                    "confidence": signal.get("confidence", 60),
                    "reasoning": signal["reasoning"],
                })
            else:
                reason = (
                    signal.get("reasoning", "No sell trigger")
                    if signal
                    else "No sell trigger"
                )
                hold_signals.append({"symbol": sym, "action": "HOLD", "reason": reason})

            await asyncio.sleep(0.5)
        except Exception as e:
            logger.error(f"Sell scan error for {holding.get('stock_symbol')}: {e}")

    return {
        "scanned": len(holdings),
        "sell_signals": sell_signals,
        "hold_signals": hold_signals,
    }


# ---------------------------------------------------------------------------
# Order execution helper
# ---------------------------------------------------------------------------

async def _execute_single_approval(rec_id: str):
    """Execute a single trade approval — places the order and updates records."""
    rec = await db.trade_recommendations.find_one({"id": rec_id}, {"_id": 0})
    if not rec:
        raise ValueError(f"Recommendation {rec_id} not found")
    if rec["status"] != "pending":
        raise ValueError(f"Recommendation is not pending (status={rec['status']})")

    now = datetime.now(timezone.utc).isoformat()
    quantity = rec["quantity"]
    price = rec["target_price"]

    upstox_action = rec["action"]
    product = rec.get("product_type", "DELIVERY")
    upstox_product = "I" if product == "INTRADAY" else "D"
    if rec["action"] == "SHORT":
        upstox_action = "SELL"
        upstox_product = "I"
    elif rec["action"] == "COVER":
        upstox_action = "BUY"
        upstox_product = "I"

    order_result = await _upstox.place_order(
        rec["stock_symbol"], upstox_action, quantity, price,
        product_type=upstox_product,
    )

    if not order_result.get("success", False):
        error_msg = order_result.get("error", "Unknown order error")
        await db.trade_recommendations.update_one(
            {"id": rec_id},
            {"$set": {"status": "failed", "error": error_msg, "updated_at": now}},
        )
        raise RuntimeError(f"Order failed: {error_msg}")

    trade_mode = order_result.get("trade_mode", "simulated")

    await db.trade_recommendations.update_one(
        {"id": rec_id},
        {"$set": {
            "status": "executed",
            "trade_mode": trade_mode,
            "executed_at": now,
            "executed_price": price,
        }},
    )

    from models import TradeHistory

    trade_history = TradeHistory(
        stock_symbol=rec["stock_symbol"],
        stock_name=rec["stock_name"],
        action=rec["action"],
        quantity=quantity,
        price=price,
        total_value=quantity * price,
        status="executed",
        trade_mode=trade_mode,
        order_id=order_result.get("order_id"),
        ai_recommendation_id=rec_id,
    )
    await db.trade_history.insert_one(trade_history.model_dump())

    from routes import update_portfolio

    await update_portfolio(
        rec["stock_symbol"], rec["stock_name"], rec["action"], quantity, price,
        rec.get("sector", ""),
        trade_mode=trade_mode,
        trade_horizon=rec.get("trade_horizon"),
        target_price=rec.get("target_price"),
        stop_loss=rec.get("stop_loss"),
        recommendation_id=rec_id,
    )


# ---------------------------------------------------------------------------
# Handler registry
# ---------------------------------------------------------------------------

_TOOL_HANDLERS = {
    "get_market_overview": _get_market_overview,
    "get_stock_quote": _get_stock_quote,
    "get_technical_analysis": _get_technical_analysis,
    "get_fundamentals": _get_fundamentals,
    "get_correlated_peers": _get_correlated_peers,
    "run_screener": _run_screener,
    "get_portfolio": _get_portfolio,
    "get_pending_trades": _get_pending_trades,
    "search_web": _search_web,
    "generate_trade_signal": _generate_trade_signal,
    "deep_research": _deep_research,
    "approve_trade": _approve_trade,
    "reject_trade": _reject_trade,
    "scan_portfolio_sells": _scan_portfolio_sells,
}


# ---------------------------------------------------------------------------
# TOOL_REGISTRY — maps tool name → FunctionDeclaration (for dynamic selection)
# ---------------------------------------------------------------------------

TOOL_REGISTRY: Dict[str, genai_types.FunctionDeclaration] = {
    decl.name: decl for decl in _ALL_DECLARATIONS
}

# Back-compat alias used by orchestrator's old import
TOOL_DECLARATIONS = _ALL_DECLARATIONS


def get_all_tool_names() -> List[str]:
    """Return sorted list of every registered tool name."""
    return sorted(TOOL_REGISTRY.keys())


def get_declarations(names: List[str]) -> List[genai_types.FunctionDeclaration]:
    """Return only the FunctionDeclarations whose names are in *names*.

    Unknown names are silently skipped so the frontend can't crash the agent.
    """
    return [TOOL_REGISTRY[n] for n in names if n in TOOL_REGISTRY]


# Pre-built tool presets the frontend can offer as quick toggles
TOOL_PRESETS: Dict[str, List[str]] = {
    "quick_chat": [],
    "market_scan": [
        "get_market_overview",
        "get_stock_quote",
        "run_screener",
        "search_web",
    ],
    "analyze": [
        "get_market_overview",
        "get_stock_quote",
        "get_technical_analysis",
        "get_fundamentals",
        "get_correlated_peers",
        "search_web",
    ],
    "deep_analyze": [
        "get_market_overview",
        "get_stock_quote",
        "get_technical_analysis",
        "get_fundamentals",
        "get_correlated_peers",
        "search_web",
        "deep_research",
        "generate_trade_signal",
    ],
    "trade": [
        "get_stock_quote",
        "get_technical_analysis",
        "generate_trade_signal",
        "get_pending_trades",
        "approve_trade",
        "reject_trade",
    ],
    "portfolio": [
        "get_portfolio",
        "get_pending_trades",
        "scan_portfolio_sells",
        "approve_trade",
        "reject_trade",
        "get_stock_quote",
    ],
    "all": get_all_tool_names(),
}
