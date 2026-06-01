"""FastAPI dependency injection — repos, upstox client, settings, and services."""
from fastapi import Depends, Request
from config import Settings
from services.market_data_service import MarketDataService
from services.portfolio_service import PortfolioService


def get_repos(request: Request):
    return request.app.state.repos


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_upstox(request: Request):
    return getattr(request.app.state, "upstox_client", None)


def get_market_data_service(
    repos=Depends(get_repos),
    upstox=Depends(get_upstox),
) -> MarketDataService:
    return MarketDataService(repos, upstox)


def get_portfolio_service(
    repos=Depends(get_repos),
    upstox=Depends(get_upstox),
) -> PortfolioService:
    return PortfolioService(repos, upstox)
