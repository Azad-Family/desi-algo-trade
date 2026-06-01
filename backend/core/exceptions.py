"""Custom exception hierarchy — raised by services, caught by route handlers."""
from fastapi import HTTPException


class AppError(Exception):
    """Base class for all application errors."""
    status_code: int = 500
    detail: str = "Internal server error"

    def to_http(self) -> HTTPException:
        return HTTPException(status_code=self.status_code, detail=self.detail)


class StockNotFoundError(AppError):
    status_code = 404
    detail = "Stock not found"


class AnalysisFailedError(AppError):
    status_code = 502
    detail = "AI analysis failed"


class OrderFailedError(AppError):
    status_code = 502
    detail = "Order placement failed"


class SandboxError(AppError):
    status_code = 400
    detail = "Sandbox operation failed"


class MarketDataError(AppError):
    status_code = 502
    detail = "Market data fetch failed"


class ConfigurationError(AppError):
    status_code = 500
    detail = "Server configuration error"
