"""Order placement and account data.

Migrated from trading.py (UpstoxClient.place_order, get_funds_and_margin,
get_holdings, get_positions). This service delegates to UpstoxClient so the
caller never touches the HTTP layer directly.
"""
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


class OrderService:
    def __init__(self, upstox_client):
        self.upstox = upstox_client

    async def place_order(
        self,
        symbol: str,
        action: str,
        quantity: int,
        price: float,
        product_type: str = "D",
    ) -> Dict[str, Any]:
        """Place a buy/sell order through Upstox.

        product_type: "D" for Delivery (CNC), "I" for Intraday.
        Returns dict with at least: order_id, status, trade_mode.
        """
        return await self.upstox.place_order(symbol, action, quantity, price, product_type)

    async def get_funds(self) -> Optional[Dict[str, Any]]:
        """Fetch available funds and margin from Upstox (equity segment)."""
        return await self.upstox.get_funds_and_margin()

    async def get_holdings(self) -> list:
        """Fetch long-term (CNC/delivery) holdings from DEMAT account."""
        return await self.upstox.get_holdings()

    async def get_positions(self) -> list:
        """Fetch short-term (intraday) open positions."""
        return await self.upstox.get_positions()
