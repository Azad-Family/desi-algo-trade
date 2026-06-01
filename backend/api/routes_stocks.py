"""Stock universe and market data endpoints.

Migrated from routes.py: root, health, /stocks/*, /market/*, /debug/upstox-config
"""
import logging
from datetime import datetime, timezone

import httpx as _httpx
from fastapi import APIRouter, Depends, HTTPException

from dependencies import get_repos, get_upstox
from models import Stock
from stock_init import initialize_stocks

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


def _mode(upstox) -> str:
    return "sandbox" if upstox.sandbox else "live"


# ── Root & health ─────────────────────────────────────────────────────────────

@router.get("/")
async def root():
    return {"message": "AI Trading Agent API - Indian Stocks", "version": "1.0.0"}


@router.get("/health")
async def health_check(repos=Depends(get_repos)):
    try:
        await repos.ping()
        stock_count = await repos.stocks.count()
        return {"status": "healthy", "database": "connected", "stocks_count": stock_count}
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        raise HTTPException(status_code=503, detail=f"Database connection failed: {str(e)}")


# ── Stock universe ─────────────────────────────────────────────────────────────

@router.get("/stocks", response_model=list[Stock])
async def get_stocks(repos=Depends(get_repos)):
    try:
        stocks = await repos.stocks.get_all()
        if not stocks:
            raise HTTPException(status_code=404, detail="No stocks found. Please initialize the stock universe.")
        return stocks
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch stocks: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to fetch stocks: {str(e)}")


@router.get("/stocks/sector/{sector}")
async def get_stocks_by_sector(sector: str, repos=Depends(get_repos)):
    return await repos.stocks.get_by_sector(sector)


@router.get("/stocks/sectors")
async def get_sectors(repos=Depends(get_repos)):
    return await repos.stocks.get_sectors_summary()


@router.post("/stocks/initialize")
async def initialize_stock_universe():
    try:
        count = await initialize_stocks()
        return {"message": f"Reinitialized {count} stocks", "count": count}
    except Exception as e:
        logger.error(f"Failed to reinitialize stocks: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to reinitialize stocks: {str(e)}")


@router.get("/stocks/{symbol}")
async def get_stock(symbol: str, repos=Depends(get_repos)):
    stock = await repos.stocks.get_by_symbol(symbol.upper())
    if not stock:
        raise HTTPException(status_code=404, detail="Stock not found")
    return stock


@router.post("/stocks/refresh")
async def refresh_stock_prices(repos=Depends(get_repos), upstox=Depends(get_upstox)):
    try:
        logger.info("📍 /api/stocks/refresh endpoint called")
        stocks = await repos.stocks.get_all_symbols()
        symbols = [s["symbol"] for s in stocks]
        logger.info(f"📦 Found {len(symbols)} stocks in database")

        if not symbols:
            raise HTTPException(status_code=400, detail="No stocks in database")

        quotes = await upstox.get_batch_quotes(symbols)
        if not quotes:
            logger.warning("No price data received from Upstox")

        updated_count = 0
        for stock in stocks:
            symbol = stock["symbol"]
            price_data = quotes.get(symbol, {})
            if price_data:
                ltp = price_data.get("ltp", 0)
                change_percent = price_data.get("change_percent", 0)
                n = await repos.stocks.update_fields(symbol, {
                    "current_price": float(ltp) if ltp else 0.0,
                    "change_percent": float(change_percent) if change_percent else 0.0,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                })
                if n > 0:
                    updated_count += 1

        portfolio_updated = 0
        mode = _mode(upstox)
        holdings = await repos.portfolio.get_many(mode)
        for h in holdings:
            sym = h["stock_symbol"]
            price_data = quotes.get(sym, {})
            ltp = float(price_data.get("ltp", 0)) if price_data else 0

            if not ltp:
                stock_doc = await repos.stocks.get_by_symbol(sym)
                if stock_doc:
                    ltp = stock_doc.get("current_price", 0)

            if ltp > 0:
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
                portfolio_updated += 1

        logger.info(f"Updated prices for {updated_count}/{len(symbols)} stocks, {portfolio_updated} portfolio holdings")
        return {
            "message": f"Updated {updated_count} stock prices, {portfolio_updated} portfolio holdings",
            "updated": updated_count,
            "portfolio_updated": portfolio_updated,
            "total": len(symbols),
            "source": "Upstox API" if quotes else "fallback",
        }
    except Exception as e:
        logger.error(f"Failed to refresh prices: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to refresh prices: {str(e)}")


# ── Market status ──────────────────────────────────────────────────────────────

@router.get("/market/status")
async def get_market_status(upstox=Depends(get_upstox)):
    return upstox.is_market_open()


@router.get("/market/debug-quote/{symbol}")
async def debug_quote(symbol: str, upstox=Depends(get_upstox)):
    instrument_key = await upstox.resolve_instrument_key(symbol.upper())
    headers = {
        "Authorization": f"Bearer {upstox.live_access_token}",
        "Accept": "application/json",
    }
    async with _httpx.AsyncClient() as client:
        resp = await client.get(
            f"{upstox.market_quote_url}/market-quote/quotes",
            params={"instrument_key": instrument_key},
            headers=headers,
            timeout=10.0,
        )
    return {
        "symbol": symbol.upper(),
        "resolved_instrument_key": instrument_key,
        "http_status": resp.status_code,
        "raw_response": resp.json() if resp.status_code == 200 else resp.text[:500],
    }


# ── Debug ──────────────────────────────────────────────────────────────────────

@router.get("/debug/upstox-config")
async def debug_upstox_config(upstox=Depends(get_upstox)):
    def mask(token: str) -> str:
        if not token:
            return "<EMPTY>"
        return f"...{token[-8:]}"
    return {
        "sandbox_flag": upstox.sandbox,
        "live_access_token": mask(upstox.live_access_token),
        "order_access_token": mask(upstox.order_access_token),
        "tokens_are_same": upstox.live_access_token == upstox.order_access_token,
        "order_base_url": upstox.order_base_url,
    }
