"""AI analysis and trade signal endpoints.

Migrated from routes.py: /ai/analyze, /ai/analysis/*, /ai/generate-recommendation/*,
                          /ai/scan-all, /debug/ai-config
"""
import asyncio
import logging
import uuid as uuid_lib
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from dependencies import get_repos, get_upstox, get_market_data_service, get_portfolio_service
from models import AIAnalysisRequest, AIAnalysisResponse, TradeRecommendation
from ai_engine import (
    get_ai_stock_analysis, generate_trade_recommendation, generate_portfolio_sell_signal,
    get_active_model, get_available_models, get_preferred_model,
)
from trading import SYMBOL_OVERRIDES
from services.market_data_service import MarketDataService
from services.portfolio_service import PortfolioService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


# ── Analysis history ───────────────────────────────────────────────────────────

@router.get("/ai/analysis/latest/{symbol}")
async def get_latest_analysis(symbol: str, repos=Depends(get_repos)):
    return await repos.analysis_history.get_latest(symbol.upper())


@router.get("/ai/analysis/latest")
async def get_latest_analysis_any(repos=Depends(get_repos)):
    return await repos.analysis_history.get_latest()


@router.get("/ai/analysis/history")
async def get_analysis_history(limit: int = 20, repos=Depends(get_repos)):
    return await repos.analysis_history.get_many(limit)


# ── AI analyze ────────────────────────────────────────────────────────────────

@router.post("/ai/analyze", response_model=AIAnalysisResponse)
async def analyze_stock(
    request: AIAnalysisRequest,
    repos=Depends(get_repos),
    upstox=Depends(get_upstox),
    market_data_svc: MarketDataService = Depends(get_market_data_service),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    symbol = request.stock_symbol.upper()
    stock = await repos.stocks.get_by_symbol(symbol)
    if not stock:
        raise HTTPException(status_code=404, detail="Stock not found")

    trade_mode = portfolio_svc.current_trade_mode()

    holding = None
    if trade_mode == "live":
        try:
            raw_holdings = await upstox.get_holdings()
            await upstox._ensure_instrument_map()
            isin_to_ts = {ik: ts for ts, ik in upstox._instrument_map.items()}
            ts_to_our = {isin_to_ts.get(v, k): k for k, v in SYMBOL_OVERRIDES.items()}
            for h in raw_holdings:
                upstox_sym = h.get("trading_symbol") or h.get("tradingsymbol", "")
                our_sym = ts_to_our.get(upstox_sym, upstox_sym)
                if our_sym == symbol and h.get("quantity", 0) > 0:
                    holding = {
                        "stock_symbol": symbol,
                        "stock_name": h.get("company_name", symbol),
                        "quantity": h["quantity"],
                        "avg_buy_price": float(h.get("average_price", 0)),
                        "current_price": float(h.get("last_price", 0)),
                        "invested_value": float(h.get("average_price", 0)) * h["quantity"],
                        "current_value": float(h.get("last_price", 0)) * h["quantity"],
                        "trade_mode": "live",
                    }
                    break
        except Exception as e:
            logger.warning(f"Could not check Upstox holdings for {symbol}: {e}")
            holding = await repos.portfolio.get_one(symbol, trade_mode)
    else:
        holding = await repos.portfolio.get_one(symbol, trade_mode)

    mode = "exit" if holding else "entry"

    try:
        technical_data, indicators_raw = await market_data_svc.get_technical_data(symbol)

        analysis = await get_ai_stock_analysis(
            symbol, stock["name"], stock["sector"],
            request.analysis_type, technical_data=technical_data,
        )

        analysis_doc = {
            "id": str(uuid_lib.uuid4()),
            "stock_symbol": symbol,
            "analysis": analysis["analysis"],
            "confidence_score": analysis["confidence_score"],
            "analysis_type": request.analysis_type,
            "trade_horizon": analysis.get("trade_horizon"),
            "key_signals": analysis.get("key_signals", {}),
            "mode": mode,
            "source": "research_page",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await repos.analysis_history.insert(analysis_doc)

        signal_generated = None
        key_signals = analysis.get("key_signals", {})
        action = key_signals.get("action", "HOLD")

        effective_action = action
        if not holding and action == "SELL":
            effective_action = "SHORT"

        if holding and action in ("SELL", "SHORT"):
            sell_rec = await generate_portfolio_sell_signal(
                holding=holding, technical_data=technical_data,
            )
            if sell_rec and sell_rec.get("action") == "SELL":
                trade_rec = TradeRecommendation(
                    stock_symbol=symbol,
                    stock_name=stock["name"],
                    sector=stock.get("sector", ""),
                    action="SELL",
                    quantity=sell_rec.get("sell_quantity", holding.get("quantity", 0)),
                    target_price=float(key_signals.get("target_price", 0) or 0),
                    current_price=indicators_raw.get("current_price", 0) if indicators_raw else 0,
                    stop_loss=float(key_signals.get("stop_loss", 0) or 0),
                    ai_reasoning=sell_rec.get("reasoning", "")[:500],
                    confidence_score=sell_rec.get("confidence", analysis["confidence_score"]),
                    trade_horizon=analysis.get("trade_horizon", "short_term"),
                    key_signals=sell_rec.get("key_signals", key_signals),
                    product_type="DELIVERY",
                    trade_mode=trade_mode,
                )
                await repos.trade_recommendations.insert(trade_rec.model_dump())
                signal_generated = {"action": "SELL", "id": trade_rec.id}

        elif not holding and effective_action in ("BUY", "SHORT"):
            max_val, risk_pct = await portfolio_svc.get_risk_settings()
            rec = await generate_trade_recommendation(
                symbol, stock["name"], stock["sector"],
                technical_data=technical_data,
                indicators_raw=indicators_raw,
                max_trade_value=max_val,
                risk_per_trade_pct=risk_pct,
            )
            if rec and rec["action"] in ("BUY", "SHORT"):
                trade_rec = TradeRecommendation(
                    stock_symbol=rec["stock_symbol"],
                    stock_name=rec["stock_name"],
                    sector=stock.get("sector", ""),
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
                    trade_mode=trade_mode,
                )
                await repos.trade_recommendations.insert(trade_rec.model_dump())
                signal_generated = {"action": rec["action"], "id": trade_rec.id}

        return AIAnalysisResponse(
            stock_symbol=symbol,
            analysis=analysis["analysis"],
            confidence_score=analysis["confidence_score"],
            trade_horizon=analysis.get("trade_horizon"),
            key_signals={
                **analysis.get("key_signals", {}),
                "mode": mode,
                "signal_generated": signal_generated,
            },
        )
    except Exception as e:
        logger.error(f"AI analysis failed: {e}")
        raise HTTPException(status_code=500, detail=f"Analysis failed: {str(e)}")


# ── Recommendation generation ──────────────────────────────────────────────────

@router.post("/ai/generate-recommendation/{symbol}")
async def generate_recommendation(
    symbol: str,
    repos=Depends(get_repos),
    market_data_svc: MarketDataService = Depends(get_market_data_service),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    stock = await repos.stocks.get_by_symbol(symbol.upper())
    if not stock:
        raise HTTPException(status_code=404, detail="Stock not found")

    try:
        technical_data, indicators_raw = await market_data_svc.get_technical_data(stock["symbol"])
        max_val, risk_pct = await portfolio_svc.get_risk_settings()

        recommendation = await generate_trade_recommendation(
            stock["symbol"], stock["name"], stock["sector"],
            technical_data=technical_data,
            indicators_raw=indicators_raw,
            max_trade_value=max_val,
            risk_per_trade_pct=risk_pct,
        )

        if not recommendation:
            raise HTTPException(status_code=500, detail="AI returned HOLD or recommendation failed validation")

        trade_rec = TradeRecommendation(
            stock_symbol=recommendation["stock_symbol"],
            stock_name=recommendation["stock_name"],
            sector=stock.get("sector", ""),
            action=recommendation["action"],
            quantity=recommendation["quantity"],
            target_price=recommendation["target_price"],
            current_price=recommendation["current_price"],
            stop_loss=recommendation.get("stop_loss"),
            ai_reasoning=recommendation["ai_reasoning"],
            confidence_score=recommendation["confidence_score"],
            trade_horizon=recommendation.get("trade_horizon", "medium_term"),
            horizon_rationale=recommendation.get("horizon_rationale"),
            key_signals=recommendation.get("key_signals", {}),
            trade_mode=portfolio_svc.current_trade_mode(),
        )
        await repos.trade_recommendations.insert(trade_rec.model_dump())
        return trade_rec
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to generate recommendation: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to generate recommendation: {str(e)}")


# ── Scan all ──────────────────────────────────────────────────────────────────

SCAN_ALL_MAX_CANDIDATES = 15


@router.post("/ai/scan-all")
async def scan_all_stocks(
    repos=Depends(get_repos),
    market_data_svc: MarketDataService = Depends(get_market_data_service),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    from screener import screen_all_stocks as run_screener

    mode = portfolio_svc.current_trade_mode()

    deleted_count = await repos.trade_recommendations.delete_many({"status": "pending", "trade_mode": mode})
    logger.info(f"Scan All [{mode}]: deleted {deleted_count} pending recommendations")

    logger.info("=== SCAN ALL: Phase 1 — Screener ===")
    screener_result = await run_screener()
    buy_candidates = screener_result.get("buy_candidates", [])
    short_candidates = screener_result.get("short_candidates", [])
    total_screened = screener_result.get("total_screened", 0)
    logger.info(
        f"Screener done: {total_screened} screened, "
        f"{len(buy_candidates)} buy + {len(short_candidates)} short candidates"
    )

    logger.info("=== SCAN ALL: Phase 2 — Deep AI analysis ===")
    top_buys = buy_candidates[:SCAN_ALL_MAX_CANDIDATES]
    top_shorts = short_candidates[:5]

    stocks_map = {s["symbol"]: s for s in await repos.stocks.get_all()}
    max_val, risk_pct = await portfolio_svc.get_risk_settings()
    generated = 0
    analyzed = 0
    scan_time = datetime.now(timezone.utc).isoformat()

    for candidate in top_buys + top_shorts:
        sym = candidate["symbol"]
        stock = stocks_map.get(sym)
        if not stock:
            continue

        analyzed += 1
        try:
            technical_data, indicators_raw = await market_data_svc.get_technical_data(sym)

            recommendation = await generate_trade_recommendation(
                sym, stock["name"], stock.get("sector", ""),
                technical_data=technical_data,
                indicators_raw=indicators_raw,
                max_trade_value=max_val,
                risk_per_trade_pct=risk_pct,
            )

            action = recommendation["action"] if recommendation else "HOLD"
            analysis_doc = {
                "id": str(uuid_lib.uuid4()),
                "stock_symbol": sym,
                "analysis": recommendation.get("ai_reasoning", "No actionable signal") if recommendation else "No actionable signal",
                "confidence_score": recommendation.get("confidence_score", 0) if recommendation else 0,
                "analysis_type": "hybrid",
                "trade_horizon": recommendation.get("trade_horizon") if recommendation else None,
                "key_signals": {
                    "action": action,
                    "screener_score": candidate.get("score"),
                    "screener_bias": candidate.get("bias"),
                    **(recommendation.get("key_signals", {}) if recommendation else {}),
                },
                "mode": "entry",
                "source": "scan_all",
                "created_at": scan_time,
            }
            await repos.analysis_history.insert(analysis_doc)

            if recommendation and recommendation["action"] in ("BUY", "SHORT"):
                trade_rec = TradeRecommendation(
                    stock_symbol=recommendation["stock_symbol"],
                    stock_name=recommendation["stock_name"],
                    sector=stock.get("sector", ""),
                    action=recommendation["action"],
                    quantity=recommendation["quantity"],
                    target_price=recommendation["target_price"],
                    current_price=recommendation["current_price"],
                    stop_loss=recommendation.get("stop_loss"),
                    ai_reasoning=recommendation["ai_reasoning"],
                    confidence_score=recommendation["confidence_score"],
                    trade_horizon=recommendation.get("trade_horizon", "medium_term"),
                    horizon_rationale=recommendation.get("horizon_rationale"),
                    key_signals=recommendation.get("key_signals", {}),
                    product_type=recommendation.get("product_type", "DELIVERY"),
                    trade_mode=mode,
                )
                await repos.trade_recommendations.insert(trade_rec.model_dump())
                generated += 1

            await asyncio.sleep(2)
        except Exception as e:
            logger.error(f"Error scanning {sym}: {e}")

    scanned_at = datetime.now(timezone.utc).isoformat()
    logger.info(f"Scan All completed: {generated} signals from {analyzed} analyzed ({total_screened} screened)")

    return {
        "message": f"Scan complete: {total_screened} screened, {analyzed} deep-analyzed, {generated} new signals. {deleted_count} old pending cleared.",
        "generated": generated,
        "screened": total_screened,
        "analyzed": analyzed,
        "deleted": deleted_count,
        "buy_candidates": len(buy_candidates),
        "short_candidates": len(short_candidates),
        "scanned_at": scanned_at,
    }


# ── Debug ──────────────────────────────────────────────────────────────────────

@router.get("/debug/ai-config")
async def debug_ai_config():
    import time
    from ai_engine import _get_model_priority, _model_mgr, MODEL_COOLDOWN_SECONDS
    from config import settings
    now = time.time()
    models = _get_model_priority()
    cooldowns = {}
    for m in models:
        cd = _model_mgr._cooldowns.get(m)
        if cd:
            remaining = max(0, MODEL_COOLDOWN_SECONDS - (now - cd))
            cooldowns[m] = f"{remaining:.0f}s remaining" if remaining > 0 else "expired"
    return {
        "active_model": get_active_model(),
        "model_priority": models,
        "cooldowns": cooldowns,
        "gemini_key_set": bool(settings.google_gemini_key),
    }
