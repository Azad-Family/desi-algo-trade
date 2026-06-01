"""Portfolio, trade history, and recommendation endpoints.

Migrated from routes.py: /portfolio/*, /funds, /recommendations/*, /trades/*
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from dependencies import get_repos, get_upstox, get_market_data_service, get_portfolio_service
from models import TradeApproval, TradeHistory, TradeRecommendation
from services.market_data_service import MarketDataService
from services.portfolio_service import PortfolioService
from ai_engine import generate_portfolio_sell_signal

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


# ── Recommendations ────────────────────────────────────────────────────────────

@router.get("/recommendations")
async def get_recommendations(
    status: Optional[str] = None,
    action: Optional[str] = None,
    repos=Depends(get_repos),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    query = {"trade_mode": mode}
    if status:
        query["status"] = status
    if action and action.upper() in ("BUY", "SELL", "SHORT"):
        query["action"] = action.upper()
    return await repos.trade_recommendations.get_many(query, limit=200)


@router.get("/recommendations/pending")
async def get_pending_recommendations(
    action: Optional[str] = None,
    repos=Depends(get_repos),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    query = {"status": "pending", "trade_mode": mode}
    if action and action.upper() in ("BUY", "SELL", "SHORT"):
        query["action"] = action.upper()
    return await repos.trade_recommendations.get_many(query, limit=100)


@router.post("/recommendations/{rec_id}/approve")
async def approve_recommendation(
    rec_id: str,
    approval: TradeApproval,
    repos=Depends(get_repos),
    upstox=Depends(get_upstox),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    try:
        rec = await repos.trade_recommendations.get_one(rec_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Recommendation not found")
        if rec["status"] != "pending":
            raise HTTPException(status_code=400, detail="Recommendation is not pending")

        new_status = "approved" if approval.approved else "rejected"
        update_data = {
            "status": new_status,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if approval.modified_quantity:
            update_data["quantity"] = approval.modified_quantity
        if approval.modified_price:
            update_data["target_price"] = approval.modified_price

        await repos.trade_recommendations.update(rec_id, update_data)

        if approval.approved:
            quantity = approval.modified_quantity or rec["quantity"]
            price = approval.modified_price or rec["target_price"]

            mode = portfolio_svc.current_trade_mode()
            if mode == "live" and rec["action"] in ("BUY", "SHORT"):
                trade_value = quantity * price
                funds = await upstox.get_funds_and_margin()
                if funds:
                    available = float(funds.get("available_margin", 0))
                    if available < trade_value:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Insufficient funds: need Rs.{trade_value:,.2f} but only Rs.{available:,.2f} available",
                        )
                else:
                    logger.warning("Could not verify funds — proceeding with order anyway")

            upstox_action = rec["action"]
            product = rec.get("product_type", "DELIVERY")
            upstox_product = "I" if product == "INTRADAY" else "D"
            if rec["action"] == "SHORT":
                upstox_action = "SELL"
                upstox_product = "I"

            order_result = await upstox.place_order(
                rec["stock_symbol"], upstox_action, quantity, price, product_type=upstox_product,
            )
            trade_mode = order_result.get("trade_mode", "simulated")

            await repos.trade_recommendations.update(rec_id, {
                "status": "executed",
                "trade_mode": trade_mode,
                "executed_at": datetime.now(timezone.utc).isoformat(),
                "executed_price": price,
            })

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
            await repos.trade_history.insert(trade_history.model_dump())

            sector = rec.get("sector", "")
            if not sector:
                stock_doc = await repos.stocks.get_by_symbol(rec["stock_symbol"])
                sector = stock_doc.get("sector", "Unknown") if stock_doc else "Unknown"

            await portfolio_svc.update_portfolio(
                rec["stock_symbol"], rec["stock_name"], rec["action"], quantity, price, sector,
                trade_mode=trade_mode,
                trade_horizon=rec.get("trade_horizon"),
                target_price=rec.get("target_price"),
                stop_loss=rec.get("stop_loss"),
                recommendation_id=rec_id,
            )

        return await repos.trade_recommendations.get_one(rec_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to approve recommendation: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to approve recommendation: {str(e)}")


# ── Portfolio ──────────────────────────────────────────────────────────────────

@router.get("/portfolio")
async def get_portfolio(
    repos=Depends(get_repos),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()

    if mode == "live":
        try:
            return await portfolio_svc.get_upstox_portfolio()
        except Exception as e:
            logger.error(f"Failed to fetch Upstox portfolio, falling back to local DB: {e}")

    holdings = await repos.portfolio.get_many(mode)
    for h in holdings:
        if not h.get("sector"):
            stock_doc = await repos.stocks.get_by_symbol(h["stock_symbol"])
            if stock_doc and stock_doc.get("sector"):
                h["sector"] = stock_doc["sector"]
                await repos.portfolio.update(h["stock_symbol"], mode, {"sector": stock_doc["sector"]})

    total_invested = sum(h.get("invested_value", 0) for h in holdings)
    total_current = sum(h.get("current_value", 0) for h in holdings)
    total_pnl = total_current - total_invested
    return {
        "holdings": holdings,
        "summary": {
            "total_invested": round(total_invested, 2),
            "total_current": round(total_current, 2),
            "total_pnl": round(total_pnl, 2),
            "total_pnl_percent": round((total_pnl / total_invested * 100) if total_invested > 0 else 0, 2),
            "holdings_count": len(holdings),
        },
        "trade_mode": mode,
    }


@router.get("/portfolio/sector-breakdown")
async def get_portfolio_sector_breakdown(
    repos=Depends(get_repos),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    if mode == "live":
        try:
            data = await portfolio_svc.get_upstox_portfolio()
            sector_agg: dict = {}
            for h in data["holdings"]:
                sec = h.get("sector", "Unknown")
                if sec not in sector_agg:
                    sector_agg[sec] = {"value": 0, "count": 0}
                sector_agg[sec]["value"] += h["current_value"]
                sector_agg[sec]["count"] += 1
            breakdown = [
                {"sector": s, "value": round(v["value"], 2), "count": v["count"]}
                for s, v in sector_agg.items()
            ]
            breakdown.sort(key=lambda x: x["value"], reverse=True)
            return breakdown
        except Exception as e:
            logger.error(f"Upstox sector breakdown failed: {e}")

    return await repos.portfolio.get_sector_breakdown(mode)


@router.get("/funds")
async def get_funds(
    upstox=Depends(get_upstox),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    if mode == "live":
        funds = await upstox.get_funds_and_margin()
        if funds:
            return {
                "available_margin": funds.get("available_margin", 0),
                "used_margin": funds.get("used_margin", 0),
                "payin_amount": funds.get("payin_amount", 0),
                "trade_mode": "live",
                "source": "upstox",
            }
        return {"available_margin": 0, "used_margin": 0, "trade_mode": "live", "error": "Could not fetch funds"}

    from sandbox import get_or_create_account
    account = await get_or_create_account()
    return {
        "available_margin": account.get("current_capital", 0),
        "used_margin": account.get("initial_capital", 100000) - account.get("current_capital", 0),
        "payin_amount": account.get("initial_capital", 100000),
        "trade_mode": "sandbox",
        "source": "sandbox",
    }


@router.post("/portfolio/refresh-prices")
async def refresh_portfolio_prices(
    repos=Depends(get_repos),
    upstox=Depends(get_upstox),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    if mode == "live":
        return {"message": "Live portfolio prices come directly from Upstox", "updated": 0}

    holdings = await repos.portfolio.get_many(mode)
    if not holdings:
        return {"message": "Portfolio is empty", "updated": 0}

    symbols = [h["stock_symbol"] for h in holdings]
    quotes = await upstox.get_batch_quotes(symbols)

    updated = 0
    for h in holdings:
        sym = h["stock_symbol"]
        price_data = quotes.get(sym)
        if not price_data:
            stock_doc = await repos.stocks.get_by_symbol(sym)
            if stock_doc and stock_doc.get("current_price", 0) > 0:
                price_data = {"ltp": stock_doc["current_price"]}

        if price_data and price_data.get("ltp"):
            ltp = float(price_data["ltp"])
            qty = h["quantity"]
            invested = h.get("invested_value", 0)
            current_val = qty * ltp
            pnl = current_val - invested
            pnl_pct = (pnl / invested * 100) if invested > 0 else 0.0
            await repos.portfolio.update(sym, mode, {
                "current_price": ltp,
                "current_value": round(current_val, 2),
                "pnl": round(pnl, 2),
                "pnl_percent": round(pnl_pct, 2),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            })
            updated += 1

    return {"message": f"Updated prices for {updated}/{len(holdings)} holdings", "updated": updated}


@router.post("/portfolio/{symbol}/sell")
async def sell_holding(
    symbol: str,
    quantity: Optional[int] = None,
    repos=Depends(get_repos),
    upstox=Depends(get_upstox),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    holding = await repos.portfolio.get_one(symbol.upper(), mode)
    if not holding:
        raise HTTPException(status_code=404, detail=f"No holding found for {symbol}")

    sell_qty = quantity or holding["quantity"]
    if sell_qty > holding["quantity"]:
        raise HTTPException(status_code=400, detail=f"Cannot sell {sell_qty}, only {holding['quantity']} held")

    price = holding.get("current_price", 0)
    if not price:
        quotes = await upstox.get_batch_quotes([symbol.upper()])
        price = float(quotes.get(symbol.upper(), {}).get("ltp", 0))

    order_result = await upstox.place_order(symbol.upper(), "SELL", sell_qty, price)
    trade_mode = order_result.get("trade_mode", "simulated")

    trade = TradeHistory(
        stock_symbol=symbol.upper(),
        stock_name=holding.get("stock_name", symbol.upper()),
        action="SELL",
        quantity=sell_qty,
        price=price,
        total_value=round(sell_qty * price, 2),
        status="executed",
        order_id=order_result.get("order_id", "MANUAL"),
        trade_mode=trade_mode,
    )
    await repos.trade_history.insert(trade.model_dump())
    await portfolio_svc.update_portfolio(
        symbol=symbol.upper(),
        name=holding.get("stock_name", symbol.upper()),
        action="SELL",
        quantity=sell_qty,
        price=price,
        sector=holding.get("sector", ""),
        trade_mode=trade_mode,
    )

    return {
        "message": f"Sold {sell_qty} shares of {symbol.upper()}",
        "order_id": order_result.get("order_id"),
        "trade_mode": trade_mode,
        "price": price,
        "total_value": round(sell_qty * price, 2),
    }


@router.post("/portfolio/scan-sells")
async def scan_portfolio_for_sells(
    repos=Depends(get_repos),
    upstox=Depends(get_upstox),
    market_data_svc: MarketDataService = Depends(get_market_data_service),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    holdings = await repos.portfolio.get_many(mode)
    if not holdings:
        return {"message": "Portfolio is empty", "signals": [], "sell_count": 0}

    symbols = [h["stock_symbol"] for h in holdings]
    quotes = await upstox.get_batch_quotes(symbols)
    for h in holdings:
        sym = h["stock_symbol"]
        if sym in quotes and quotes[sym].get("ltp"):
            h["current_price"] = float(quotes[sym]["ltp"])
            h["current_value"] = h["quantity"] * h["current_price"]

    signals = []
    sell_count = 0

    for holding in holdings:
        try:
            technical_data, _ = await market_data_svc.get_technical_data(holding["stock_symbol"])
            signal = await generate_portfolio_sell_signal(holding, technical_data=technical_data)

            if signal:
                signals.append(signal)
                if signal["action"] == "SELL" and signal.get("sell_quantity", 0) > 0:
                    sell_count += 1
                    sell_qty = min(signal["sell_quantity"], holding["quantity"])
                    trade_rec = TradeRecommendation(
                        stock_symbol=signal["stock_symbol"],
                        stock_name=signal["stock_name"],
                        sector=holding.get("sector", ""),
                        action="SELL",
                        quantity=sell_qty,
                        target_price=holding.get("current_price", 0),
                        current_price=holding.get("current_price", 0),
                        stop_loss=signal.get("revised_stop_loss"),
                        ai_reasoning=f"[PORTFOLIO SELL SIGNAL] {signal['reasoning']} | Horizon: {signal.get('horizon_assessment', 'N/A')}",
                        confidence_score=signal.get("confidence", 60),
                        trade_horizon=holding.get("trade_horizon", "medium_term"),
                        key_signals=signal.get("key_signals", {}),
                        trade_mode=mode,
                    )
                    await repos.trade_recommendations.insert(trade_rec.model_dump())

            await asyncio.sleep(2)
        except Exception as e:
            logger.error(f"Error scanning {holding['stock_symbol']}: {e}")
            signals.append({"stock_symbol": holding["stock_symbol"], "action": "ERROR", "reasoning": str(e)})

    scanned_at = datetime.now(timezone.utc).isoformat()
    logger.info(f"Portfolio Sell Scan: {sell_count} SELL signals from {len(holdings)} holdings")

    return {
        "message": f"Scanned {len(holdings)} holdings, {sell_count} sell signals generated.",
        "signals": signals,
        "sell_count": sell_count,
        "total_holdings": len(holdings),
        "scanned_at": scanned_at,
    }


# ── Trade history ──────────────────────────────────────────────────────────────

@router.get("/trades/history")
async def get_trade_history(
    limit: int = 50,
    repos=Depends(get_repos),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    return await repos.trade_history.get_many(mode, limit)


@router.get("/trades/stats")
async def get_trade_stats(
    repos=Depends(get_repos),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    mode_filter = {"trade_mode": mode}
    total_trades = await repos.trade_history.count(mode_filter)
    buy_trades = await repos.trade_history.count({**mode_filter, "action": "BUY"})
    sell_trades = await repos.trade_history.count({**mode_filter, "action": "SELL"})
    total_value = await repos.trade_history.sum_total_value(mode)
    return {
        "total_trades": total_trades,
        "buy_trades": buy_trades,
        "sell_trades": sell_trades,
        "total_traded_value": round(total_value, 2),
        "trade_mode": mode,
    }
