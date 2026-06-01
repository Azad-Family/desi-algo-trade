"""Stock initialization utilities"""
import logging
import asyncio
from models import Stock
from stock_data import STOCK_UNIVERSE
from repositories import repos

logger = logging.getLogger(__name__)

_init_lock = asyncio.Lock()


async def initialize_stocks():
    """Initialize stock universe with all predefined stocks."""
    async with _init_lock:
        logger.info("Starting stock initialization...")
        try:
            await repos.stocks.delete_all()
            logger.info("Cleared existing stocks")

            stocks = []
            for stock_data in STOCK_UNIVERSE:
                stock = Stock(
                    symbol=stock_data["symbol"],
                    name=stock_data["name"],
                    sector=stock_data["sector"],
                    current_price=0.0,
                    change_percent=0.0,
                )
                stocks.append(stock.model_dump())

            if stocks:
                count = await repos.stocks.insert_many(stocks)
                logger.info(f"✓ Inserted {count} stocks successfully")
                return count

            return 0

        except Exception as e:
            logger.error(f"✗ Failed to initialize stocks: {e}")
            raise


async def get_stock_count():
    """Get current count of stocks in database."""
    return await repos.stocks.count()
