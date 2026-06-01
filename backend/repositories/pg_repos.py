"""PostgreSQL repository implementations using SQLAlchemy async."""
from typing import Any, Dict, List, Optional
from sqlalchemy import select, update, delete, func, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from repositories.base import (
    Repos, StocksRepo, SettingsRepo, TradeRecommendationsRepo, PortfolioRepo,
    TradeHistoryRepo, AnalysisHistoryRepo, AgentSessionsRepo, CandleCacheRepo,
    ScreenerResultsRepo, SandboxAccountRepo, SandboxHoldingsRepo,
    SandboxTradesRepo, SchedulerConfigRepo, SchedulerLogsRepo,
)
from pg_models import (
    StockRow, SettingsRow, TradeRecommendationRow, PortfolioRow, TradeHistoryRow,
    AnalysisHistoryRow, AgentSessionRow, CandleCacheRow, ScreenerResultRow,
    SandboxAccountRow, SandboxHoldingRow, SandboxTradeRow,
    SchedulerConfigRow, SchedulerLogRow,
)


def _row(row) -> Dict:
    """Convert a SQLAlchemy ORM row to a plain dict."""
    if row is None:
        return None
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


def _rows(rows) -> List[Dict]:
    return [_row(r) for r in rows]


class PgStocksRepo(StocksRepo):
    def __init__(self, sf): self._sf = sf

    async def get_all(self):
        async with self._sf() as s:
            r = await s.execute(select(StockRow))
            return _rows(r.scalars().all())

    async def get_all_minimal(self):
        async with self._sf() as s:
            r = await s.execute(select(StockRow.symbol, StockRow.name, StockRow.sector, StockRow.current_price))
            return [dict(row._mapping) for row in r.all()]

    async def get_all_symbols(self):
        async with self._sf() as s:
            r = await s.execute(select(StockRow.symbol))
            return [{"symbol": row.symbol} for row in r.all()]

    async def get_by_symbol(self, symbol):
        async with self._sf() as s:
            r = await s.execute(select(StockRow).where(StockRow.symbol == symbol))
            return _row(r.scalar_one_or_none())

    async def get_by_sector(self, sector):
        async with self._sf() as s:
            r = await s.execute(select(StockRow).where(StockRow.sector == sector))
            return _rows(r.scalars().all())

    async def get_sectors_summary(self):
        async with self._sf() as s:
            r = await s.execute(
                select(StockRow.sector, func.count(StockRow.id).label("count"))
                .group_by(StockRow.sector)
                .order_by(func.count(StockRow.id).desc())
            )
            return [{"sector": row.sector, "count": row.count} for row in r.all()]

    async def count(self):
        async with self._sf() as s:
            r = await s.execute(select(func.count(StockRow.id)))
            return r.scalar_one()

    async def delete_all(self):
        async with self._sf() as s:
            await s.execute(delete(StockRow))
            await s.commit()

    async def insert_many(self, stocks):
        async with self._sf() as s:
            s.add_all([StockRow(**{k: v for k, v in d.items() if hasattr(StockRow, k)}) for d in stocks])
            await s.commit()
        return len(stocks)

    async def update_fields(self, symbol, data):
        clean = {k: v for k, v in data.items() if hasattr(StockRow, k)}
        async with self._sf() as s:
            r = await s.execute(update(StockRow).where(StockRow.symbol == symbol).values(**clean))
            await s.commit()
            return r.rowcount


class PgSettingsRepo(SettingsRepo):
    def __init__(self, sf): self._sf = sf

    async def get(self):
        async with self._sf() as s:
            r = await s.execute(select(SettingsRow).where(SettingsRow.id == "main_settings"))
            return _row(r.scalar_one_or_none())

    async def upsert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(SettingsRow, k) and k not in ("upstox_api_key", "upstox_api_secret", "upstox_access_token")}
        async with self._sf() as s:
            existing = await s.get(SettingsRow, "main_settings")
            if existing:
                for k, v in clean.items():
                    setattr(existing, k, v)
            else:
                clean.setdefault("id", "main_settings")
                s.add(SettingsRow(**clean))
            await s.commit()


class PgTradeRecommendationsRepo(TradeRecommendationsRepo):
    def __init__(self, sf): self._sf = sf

    async def get_many(self, filter, limit=200):
        async with self._sf() as s:
            q = select(TradeRecommendationRow)
            for k, v in filter.items():
                if hasattr(TradeRecommendationRow, k):
                    q = q.where(getattr(TradeRecommendationRow, k) == v)
            q = q.order_by(TradeRecommendationRow.created_at.desc()).limit(limit)
            r = await s.execute(q)
            return _rows(r.scalars().all())

    async def get_one(self, rec_id):
        async with self._sf() as s:
            r = await s.execute(select(TradeRecommendationRow).where(TradeRecommendationRow.id == rec_id))
            return _row(r.scalar_one_or_none())

    async def get_one_by(self, filter):
        async with self._sf() as s:
            q = select(TradeRecommendationRow)
            for k, v in filter.items():
                if hasattr(TradeRecommendationRow, k):
                    q = q.where(getattr(TradeRecommendationRow, k) == v)
            r = await s.execute(q.limit(1))
            return _row(r.scalar_one_or_none())

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(TradeRecommendationRow, k)}
        async with self._sf() as s:
            s.add(TradeRecommendationRow(**clean))
            await s.commit()

    async def update(self, rec_id, data):
        clean = {k: v for k, v in data.items() if hasattr(TradeRecommendationRow, k)}
        async with self._sf() as s:
            await s.execute(update(TradeRecommendationRow).where(TradeRecommendationRow.id == rec_id).values(**clean))
            await s.commit()

    async def update_many(self, filter, data):
        clean_data = {k: v for k, v in data.items() if hasattr(TradeRecommendationRow, k)}
        q = update(TradeRecommendationRow)
        for k, v in filter.items():
            if hasattr(TradeRecommendationRow, k):
                q = q.where(getattr(TradeRecommendationRow, k) == v)
        async with self._sf() as s:
            r = await s.execute(q.values(**clean_data))
            await s.commit()
            return r.rowcount

    async def delete_many(self, filter):
        q = delete(TradeRecommendationRow)
        for k, v in filter.items():
            if hasattr(TradeRecommendationRow, k):
                q = q.where(getattr(TradeRecommendationRow, k) == v)
        async with self._sf() as s:
            r = await s.execute(q)
            await s.commit()
            return r.rowcount

    async def count(self, filter):
        q = select(func.count(TradeRecommendationRow.id))
        for k, v in filter.items():
            if hasattr(TradeRecommendationRow, k):
                q = q.where(getattr(TradeRecommendationRow, k) == v)
        async with self._sf() as s:
            r = await s.execute(q)
            return r.scalar_one()


class PgPortfolioRepo(PortfolioRepo):
    def __init__(self, sf): self._sf = sf

    async def get_many(self, trade_mode):
        async with self._sf() as s:
            r = await s.execute(select(PortfolioRow).where(PortfolioRow.trade_mode == trade_mode))
            return _rows(r.scalars().all())

    async def get_one(self, symbol, trade_mode):
        async with self._sf() as s:
            r = await s.execute(select(PortfolioRow).where(PortfolioRow.stock_symbol == symbol, PortfolioRow.trade_mode == trade_mode))
            return _row(r.scalar_one_or_none())

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(PortfolioRow, k)}
        async with self._sf() as s:
            s.add(PortfolioRow(**clean))
            await s.commit()

    async def update(self, symbol, trade_mode, data):
        clean = {k: v for k, v in data.items() if hasattr(PortfolioRow, k)}
        async with self._sf() as s:
            await s.execute(update(PortfolioRow).where(PortfolioRow.stock_symbol == symbol, PortfolioRow.trade_mode == trade_mode).values(**clean))
            await s.commit()

    async def delete(self, symbol, trade_mode):
        async with self._sf() as s:
            await s.execute(delete(PortfolioRow).where(PortfolioRow.stock_symbol == symbol, PortfolioRow.trade_mode == trade_mode))
            await s.commit()

    async def get_sector_breakdown(self, trade_mode):
        async with self._sf() as s:
            r = await s.execute(
                select(PortfolioRow.sector, func.sum(PortfolioRow.current_value).label("value"), func.count(PortfolioRow.id).label("count"))
                .where(PortfolioRow.trade_mode == trade_mode)
                .group_by(PortfolioRow.sector)
                .order_by(func.sum(PortfolioRow.current_value).desc())
            )
            return [{"sector": row.sector, "value": float(row.value or 0), "count": row.count} for row in r.all()]


class PgTradeHistoryRepo(TradeHistoryRepo):
    def __init__(self, sf): self._sf = sf

    async def get_many(self, trade_mode, limit=50):
        async with self._sf() as s:
            r = await s.execute(select(TradeHistoryRow).where(TradeHistoryRow.trade_mode == trade_mode).order_by(TradeHistoryRow.executed_at.desc()).limit(limit))
            return _rows(r.scalars().all())

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(TradeHistoryRow, k)}
        async with self._sf() as s:
            s.add(TradeHistoryRow(**clean))
            await s.commit()

    async def count(self, filter):
        q = select(func.count(TradeHistoryRow.id))
        for k, v in filter.items():
            if hasattr(TradeHistoryRow, k):
                q = q.where(getattr(TradeHistoryRow, k) == v)
        # Handle date range filter for "executed_at >= date"
        if "executed_at" in filter and isinstance(filter["executed_at"], dict):
            gte = filter["executed_at"].get("$gte")
            if gte:
                q = select(func.count(TradeHistoryRow.id)).where(TradeHistoryRow.executed_at >= gte)
                if "trade_mode" in filter:
                    q = q.where(TradeHistoryRow.trade_mode == filter["trade_mode"])
        async with self._sf() as s:
            r = await s.execute(q)
            return r.scalar_one()

    async def sum_total_value(self, trade_mode):
        async with self._sf() as s:
            r = await s.execute(select(func.sum(TradeHistoryRow.total_value)).where(TradeHistoryRow.trade_mode == trade_mode))
            return float(r.scalar_one() or 0.0)


class PgAnalysisHistoryRepo(AnalysisHistoryRepo):
    def __init__(self, sf): self._sf = sf

    async def get_latest(self, symbol=None):
        q = select(AnalysisHistoryRow)
        if symbol:
            q = q.where(AnalysisHistoryRow.stock_symbol == symbol)
        q = q.order_by(AnalysisHistoryRow.created_at.desc()).limit(1)
        async with self._sf() as s:
            r = await s.execute(q)
            return _row(r.scalar_one_or_none())

    async def get_many(self, limit=20):
        async with self._sf() as s:
            r = await s.execute(
                select(AnalysisHistoryRow.id, AnalysisHistoryRow.stock_symbol, AnalysisHistoryRow.confidence_score,
                       AnalysisHistoryRow.analysis_type, AnalysisHistoryRow.trade_horizon, AnalysisHistoryRow.key_signals,
                       AnalysisHistoryRow.mode, AnalysisHistoryRow.source, AnalysisHistoryRow.created_at)
                .order_by(AnalysisHistoryRow.created_at.desc()).limit(limit)
            )
            return [dict(row._mapping) for row in r.all()]

    async def get_recent_summary(self, limit=8):
        async with self._sf() as s:
            r = await s.execute(
                select(AnalysisHistoryRow.stock_symbol, AnalysisHistoryRow.confidence_score, AnalysisHistoryRow.trade_horizon,
                       AnalysisHistoryRow.source, AnalysisHistoryRow.created_at, AnalysisHistoryRow.analysis_type)
                .order_by(AnalysisHistoryRow.created_at.desc()).limit(limit)
            )
            return [dict(row._mapping) for row in r.all()]

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(AnalysisHistoryRow, k)}
        async with self._sf() as s:
            s.add(AnalysisHistoryRow(**clean))
            await s.commit()

    async def count_since(self, date_prefix):
        async with self._sf() as s:
            r = await s.execute(select(func.count(AnalysisHistoryRow.id)).where(AnalysisHistoryRow.created_at >= date_prefix))
            return r.scalar_one()


class PgAgentSessionsRepo(AgentSessionsRepo):
    def __init__(self, sf): self._sf = sf

    async def get_by_id(self, session_id):
        async with self._sf() as s:
            r = await s.execute(select(AgentSessionRow).where(AgentSessionRow.session_id == session_id))
            return _row(r.scalar_one_or_none())

    async def get_latest_today(self, date):
        async with self._sf() as s:
            r = await s.execute(select(AgentSessionRow).where(AgentSessionRow.date == date).order_by(AgentSessionRow.created_at.desc()).limit(1))
            return _row(r.scalar_one_or_none())

    async def get_many(self, limit=30):
        async with self._sf() as s:
            r = await s.execute(
                select(AgentSessionRow.session_id, AgentSessionRow.date, AgentSessionRow.created_at, AgentSessionRow.updated_at, AgentSessionRow.context)
                .order_by(AgentSessionRow.created_at.desc()).limit(limit)
            )
            return [dict(row._mapping) for row in r.all()]

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(AgentSessionRow, k)}
        async with self._sf() as s:
            s.add(AgentSessionRow(**clean))
            await s.commit()

    async def replace(self, session_id, data):
        clean = {k: v for k, v in data.items() if hasattr(AgentSessionRow, k) and k != "session_id"}
        async with self._sf() as s:
            existing = await s.get(AgentSessionRow, session_id)
            if existing:
                for k, v in clean.items():
                    setattr(existing, k, v)
            else:
                clean["session_id"] = session_id
                s.add(AgentSessionRow(**clean))
            await s.commit()


class PgCandleCacheRepo(CandleCacheRepo):
    def __init__(self, sf): self._sf = sf

    async def get(self, symbol):
        async with self._sf() as s:
            r = await s.execute(select(CandleCacheRow).where(CandleCacheRow.symbol == symbol))
            return _row(r.scalar_one_or_none())

    async def upsert(self, symbol, data):
        async with self._sf() as s:
            existing = await s.get(CandleCacheRow, symbol)
            if existing:
                for k, v in data.items():
                    if hasattr(CandleCacheRow, k):
                        setattr(existing, k, v)
            else:
                clean = {k: v for k, v in data.items() if hasattr(CandleCacheRow, k)}
                clean["symbol"] = symbol
                s.add(CandleCacheRow(**clean))
            await s.commit()


class PgScreenerResultsRepo(ScreenerResultsRepo):
    def __init__(self, sf): self._sf = sf

    async def get_latest(self):
        async with self._sf() as s:
            r = await s.execute(select(ScreenerResultRow).order_by(ScreenerResultRow.scan_time.desc()).limit(1))
            return _row(r.scalar_one_or_none())

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(ScreenerResultRow, k)}
        async with self._sf() as s:
            s.add(ScreenerResultRow(**clean))
            await s.commit()

    async def delete_all(self):
        async with self._sf() as s:
            await s.execute(delete(ScreenerResultRow))
            await s.commit()


class PgSandboxAccountRepo(SandboxAccountRepo):
    def __init__(self, sf): self._sf = sf

    async def get(self):
        async with self._sf() as s:
            r = await s.execute(select(SandboxAccountRow).where(SandboxAccountRow.id == "sandbox_account"))
            return _row(r.scalar_one_or_none())

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(SandboxAccountRow, k)}
        async with self._sf() as s:
            s.add(SandboxAccountRow(**clean))
            await s.commit()

    async def update(self, data):
        clean = {k: v for k, v in data.items() if hasattr(SandboxAccountRow, k)}
        async with self._sf() as s:
            await s.execute(update(SandboxAccountRow).where(SandboxAccountRow.id == "sandbox_account").values(**clean))
            await s.commit()

    async def delete_all(self):
        async with self._sf() as s:
            await s.execute(delete(SandboxAccountRow))
            await s.commit()


class PgSandboxHoldingsRepo(SandboxHoldingsRepo):
    def __init__(self, sf): self._sf = sf

    async def get_all(self):
        async with self._sf() as s:
            r = await s.execute(select(SandboxHoldingRow))
            return _rows(r.scalars().all())

    async def get_by_symbol_and_type(self, symbol, product_type=None):
        q = select(SandboxHoldingRow).where(SandboxHoldingRow.stock_symbol == symbol)
        if product_type:
            q = q.where(SandboxHoldingRow.product_type == product_type)
        async with self._sf() as s:
            r = await s.execute(q.limit(1))
            return _row(r.scalar_one_or_none())

    async def get_by_product_type(self, product_type):
        async with self._sf() as s:
            r = await s.execute(select(SandboxHoldingRow).where(SandboxHoldingRow.product_type == product_type))
            return _rows(r.scalars().all())

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(SandboxHoldingRow, k)}
        async with self._sf() as s:
            s.add(SandboxHoldingRow(**clean))
            await s.commit()

    async def update(self, holding_id, data):
        clean = {k: v for k, v in data.items() if hasattr(SandboxHoldingRow, k)}
        async with self._sf() as s:
            await s.execute(update(SandboxHoldingRow).where(SandboxHoldingRow.id == holding_id).values(**clean))
            await s.commit()

    async def delete(self, holding_id):
        async with self._sf() as s:
            await s.execute(delete(SandboxHoldingRow).where(SandboxHoldingRow.id == holding_id))
            await s.commit()

    async def delete_all(self):
        async with self._sf() as s:
            await s.execute(delete(SandboxHoldingRow))
            await s.commit()


class PgSandboxTradesRepo(SandboxTradesRepo):
    def __init__(self, sf): self._sf = sf

    async def get_all(self, limit=1000):
        async with self._sf() as s:
            r = await s.execute(select(SandboxTradeRow).order_by(SandboxTradeRow.exited_at.desc()).limit(limit))
            return _rows(r.scalars().all())

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(SandboxTradeRow, k)}
        async with self._sf() as s:
            s.add(SandboxTradeRow(**clean))
            await s.commit()

    async def delete_all(self):
        async with self._sf() as s:
            await s.execute(delete(SandboxTradeRow))
            await s.commit()


class PgSchedulerConfigRepo(SchedulerConfigRepo):
    def __init__(self, sf): self._sf = sf

    async def get(self):
        async with self._sf() as s:
            r = await s.execute(select(SchedulerConfigRow).where(SchedulerConfigRow.id == "scheduler_config"))
            return _row(r.scalar_one_or_none())

    async def upsert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(SchedulerConfigRow, k)}
        async with self._sf() as s:
            existing = await s.get(SchedulerConfigRow, "scheduler_config")
            if existing:
                for k, v in clean.items():
                    setattr(existing, k, v)
            else:
                clean.setdefault("id", "scheduler_config")
                s.add(SchedulerConfigRow(**clean))
            await s.commit()


class PgSchedulerLogsRepo(SchedulerLogsRepo):
    def __init__(self, sf): self._sf = sf

    async def insert(self, data):
        clean = {k: v for k, v in data.items() if hasattr(SchedulerLogRow, k)}
        async with self._sf() as s:
            s.add(SchedulerLogRow(**clean))
            await s.commit()

    async def update(self, log_id, data):
        clean = {k: v for k, v in data.items() if hasattr(SchedulerLogRow, k)}
        async with self._sf() as s:
            await s.execute(update(SchedulerLogRow).where(SchedulerLogRow.id == log_id).values(**clean))
            await s.commit()

    async def get_many(self, limit=20):
        async with self._sf() as s:
            r = await s.execute(select(SchedulerLogRow).order_by(SchedulerLogRow.started_at.desc()).limit(limit))
            return _rows(r.scalars().all())


class PgRepos(Repos):
    def __init__(self, session_factory):
        self.stocks = PgStocksRepo(session_factory)
        self.settings = PgSettingsRepo(session_factory)
        self.trade_recommendations = PgTradeRecommendationsRepo(session_factory)
        self.portfolio = PgPortfolioRepo(session_factory)
        self.trade_history = PgTradeHistoryRepo(session_factory)
        self.analysis_history = PgAnalysisHistoryRepo(session_factory)
        self.agent_sessions = PgAgentSessionsRepo(session_factory)
        self.candle_cache = PgCandleCacheRepo(session_factory)
        self.screener_results = PgScreenerResultsRepo(session_factory)
        self.sandbox_account = PgSandboxAccountRepo(session_factory)
        self.sandbox_holdings = PgSandboxHoldingsRepo(session_factory)
        self.sandbox_trades = PgSandboxTradesRepo(session_factory)
        self.scheduler_config = PgSchedulerConfigRepo(session_factory)
        self.scheduler_logs = PgSchedulerLogsRepo(session_factory)
        self._sf = session_factory

    async def ping(self):
        async with self._sf() as s:
            await s.execute(text("SELECT 1"))
