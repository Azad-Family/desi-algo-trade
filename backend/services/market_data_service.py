"""Market data service — candle fetching, indicator computation, live prices, historical candles.

Extracted from routes.py (_get_technical_data) and trading.py (UpstoxClient market data methods).
"""
import logging
from typing import Dict, Any, Optional, List
from candle_cache import get_candles as get_candles_cached
from indicators import compute_indicators, format_indicators_for_prompt, format_technical_numbers_for_ai

logger = logging.getLogger(__name__)


class MarketDataService:
    def __init__(self, repos, upstox_client):
        self.repos = repos
        self.upstox = upstox_client

    async def get_technical_data(self, symbol: str) -> tuple:
        """Get candles from cache, compute indicators, patch live LTP.

        Returns (formatted_string, raw_indicators_dict). On failure returns ("", None).
        """
        try:
            candles = await get_candles_cached(symbol, self.repos, self.upstox)
            if candles:
                indicators = compute_indicators(candles)
                if indicators:
                    try:
                        quotes = await self.upstox.get_batch_quotes([symbol])
                        live = quotes.get(symbol)
                        if live and live.get("ltp") and float(live["ltp"]) > 0:
                            ltp = round(float(live["ltp"]), 2)
                            candle_close = indicators["current_price"]
                            indicators["current_price"] = ltp
                            indicators["live_ltp"] = ltp
                            indicators["prev_day_close"] = candle_close
                            indicators["live_change_pct"] = round(
                                (ltp - candle_close) / candle_close * 100, 2
                            ) if candle_close else 0
                            logger.debug(
                                f"{symbol}: patched price {candle_close} → {ltp} "
                                f"({indicators['live_change_pct']:+.2f}%)"
                            )
                    except Exception as e:
                        logger.debug(f"Could not fetch live price for {symbol}: {e}")

                    full_block = format_indicators_for_prompt(indicators)
                    numbers_block = format_technical_numbers_for_ai(indicators)
                    technical_data = f"{numbers_block}\n\n{full_block}" if numbers_block else full_block
                    return technical_data, indicators
        except Exception as e:
            logger.warning(f"Could not get technical data for {symbol}: {e}")
        return "", None

    async def get_market_quote(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Get real-time market quote for a single stock."""
        return await self.upstox.get_market_quote(symbol)

    async def get_batch_quotes(self, symbols: List[str]) -> Dict[str, Any]:
        """Get market quotes for multiple stocks (up to 50 per batch)."""
        return await self.upstox.get_batch_quotes(symbols)

    async def get_historical_candles(
        self,
        symbol: str,
        unit: str = "days",
        interval: int = 1,
        from_date: str = None,
        to_date: str = None,
    ) -> list:
        """Fetch historical OHLCV candle data from Upstox V3 API."""
        return await self.upstox.get_historical_candles(
            symbol, unit=unit, interval=interval, from_date=from_date, to_date=to_date
        )

    def is_market_open(self) -> Dict[str, Any]:
        """Check if NSE market is currently open."""
        return self.upstox.is_market_open()
