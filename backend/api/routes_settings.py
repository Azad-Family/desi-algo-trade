"""Settings and dashboard endpoints.

Migrated from routes.py: /settings/*, /dashboard/*
"""
import logging
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException

from dependencies import get_repos, get_upstox, get_portfolio_service
from models import Settings
from ai_engine import get_active_model, get_available_models, get_preferred_model, set_preferred_model
from services.portfolio_service import PortfolioService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


# ── Settings ───────────────────────────────────────────────────────────────────

@router.get("/settings")
async def get_settings(repos=Depends(get_repos)):
    settings = await repos.settings.get()
    if not settings:
        default_settings = Settings()
        await repos.settings.upsert(default_settings.model_dump())
        settings = default_settings.model_dump()
    for legacy_key in ("upstox_api_key", "upstox_api_secret", "upstox_access_token"):
        settings.pop(legacy_key, None)
    return settings


@router.post("/settings")
async def update_settings(settings: Settings, repos=Depends(get_repos)):
    settings_dict = settings.model_dump()
    settings_dict["updated_at"] = datetime.now(timezone.utc).isoformat()
    await repos.settings.upsert(settings_dict)
    return {"message": "Settings updated successfully"}


@router.get("/settings/models")
async def get_models():
    return {
        "available": get_available_models(),
        "preferred": get_preferred_model(),
        "active": get_active_model(),
    }


@router.post("/settings/model")
async def set_model(body: dict, repos=Depends(get_repos)):
    model = body.get("model")
    available = get_available_models()
    if model and model not in available:
        raise HTTPException(status_code=400, detail=f"Unknown model. Available: {available}")
    set_preferred_model(model)
    await repos.settings.upsert({"gemini_model": model, "updated_at": datetime.now(timezone.utc).isoformat()})
    return {"message": f"Model set to {model or 'auto'}", "active": get_active_model()}


@router.get("/settings/upstox-status")
async def get_upstox_status(upstox=Depends(get_upstox)):
    def mask(token: str):
        if not token:
            return None
        return f"****{token[-6:]}"

    sandbox = upstox.sandbox
    live_token = upstox.live_access_token
    order_token = upstox.order_access_token

    status = {
        "order_mode": "sandbox" if sandbox else "live",
        "market_data_token": mask(live_token) if live_token else None,
        "order_token": mask(order_token) if order_token else None,
        "market_data_ok": bool(live_token),
        "orders_ok": bool(order_token),
        "tokens_source": ".env (UPSTOX_ACCESS_TOKEN) or database (webhook flow)",
        "env_file_hint": "Use POST /api/auth/upstox/request-token to request a new token, or set UPSTOX_ACCESS_TOKEN in backend/.env and restart.",
    }

    if live_token:
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    "https://api.upstox.com/v2/market/status/NSE",
                    headers={"Authorization": f"Bearer {live_token}", "Accept": "application/json"},
                    timeout=5.0,
                )
                if resp.status_code == 200:
                    status["market_data_connectivity"] = "ok"
                elif resp.status_code == 401:
                    status["market_data_connectivity"] = "token expired — regenerate UPSTOX_ACCESS_TOKEN"
                else:
                    status["market_data_connectivity"] = f"HTTP {resp.status_code}"
        except Exception as e:
            status["market_data_connectivity"] = f"error: {e}"
    else:
        status["market_data_connectivity"] = "no token"

    if order_token:
        order_check_url = (
            "https://api-sandbox.upstox.com/v2/order/retrieve-all" if sandbox
            else "https://api.upstox.com/v2/order/retrieve-all"
        )
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    order_check_url,
                    headers={"Authorization": f"Bearer {order_token}", "Accept": "application/json"},
                    timeout=5.0,
                )
                if resp.status_code == 200:
                    status["order_connectivity"] = "ok"
                elif resp.status_code == 401:
                    token_label = "UPSTOX_SANDBOX_ACCESS_TOKEN" if sandbox else "UPSTOX_ACCESS_TOKEN"
                    status["order_connectivity"] = f"token expired — regenerate {token_label}"
                else:
                    status["order_connectivity"] = f"HTTP {resp.status_code}"
        except Exception as e:
            status["order_connectivity"] = f"error: {e}"
    else:
        status["order_connectivity"] = "no token"

    return status


# ── Dashboard ──────────────────────────────────────────────────────────────────

@router.get("/dashboard/stats")
async def get_dashboard_stats(
    repos=Depends(get_repos),
    upstox=Depends(get_upstox),
    portfolio_svc: PortfolioService = Depends(get_portfolio_service),
):
    mode = portfolio_svc.current_trade_mode()
    mode_filter = {"trade_mode": mode}

    if mode == "live":
        try:
            portfolio_data = await portfolio_svc.get_upstox_portfolio()
            summary = portfolio_data["summary"]
            total_invested = summary["total_invested"]
            total_current = summary["total_current"]
            holdings_count = summary["holdings_count"]
        except Exception:
            total_invested = total_current = 0
            holdings_count = 0
    else:
        portfolio = await repos.portfolio.get_many(mode)
        total_invested = sum(h.get("invested_value", 0) for h in portfolio)
        total_current = sum(h.get("current_value", 0) for h in portfolio)
        holdings_count = len(portfolio)

    available_margin = 0
    if mode == "live":
        funds = await upstox.get_funds_and_margin()
        if funds:
            available_margin = float(funds.get("available_margin", 0))
    else:
        from sandbox import get_or_create_account
        account = await get_or_create_account()
        available_margin = account.get("current_capital", 0)

    pending_count = await repos.trade_recommendations.count({"status": "pending", **mode_filter})

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    today_trades = await repos.trade_history.count({"executed_at": {"$gte": today_start}, **mode_filter})

    stock_count = await repos.stocks.count()

    return {
        "portfolio_value": round(total_current, 2),
        "total_invested": round(total_invested, 2),
        "total_pnl": round(total_current - total_invested, 2),
        "pnl_percent": round(
            (total_current - total_invested) / total_invested * 100, 2
        ) if total_invested > 0 else 0,
        "available_margin": round(available_margin, 2),
        "pending_recommendations": pending_count,
        "today_trades": today_trades,
        "total_stocks": stock_count,
        "holdings_count": holdings_count,
        "trade_mode": mode,
    }
