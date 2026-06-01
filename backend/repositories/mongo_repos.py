"""MongoDB repository implementations using Motor."""
from typing import Any, Dict, List, Optional

from repositories.base import (
    Repos, StocksRepo, SettingsRepo, TradeRecommendationsRepo, PortfolioRepo,
    TradeHistoryRepo, AnalysisHistoryRepo, AgentSessionsRepo, CandleCacheRepo,
    ScreenerResultsRepo, SandboxAccountRepo, SandboxHoldingsRepo,
    SandboxTradesRepo, SchedulerConfigRepo, SchedulerLogsRepo,
)

_P = {"_id": 0}  # default projection — omit mongo _id


class MongoStocksRepo(StocksRepo):
    def __init__(self, col): self._c = col

    async def get_all(self): return await self._c.find({}, _P).to_list(500)
    async def get_all_minimal(self): return await self._c.find({}, {**_P, "symbol": 1, "name": 1, "sector": 1, "current_price": 1}).to_list(500)
    async def get_all_symbols(self): return await self._c.find({}, {**_P, "symbol": 1}).to_list(500)
    async def get_by_symbol(self, symbol): return await self._c.find_one({"symbol": symbol}, _P)
    async def get_by_sector(self, sector): return await self._c.find({"sector": sector}, _P).to_list(500)

    async def get_sectors_summary(self):
        pipeline = [{"$group": {"_id": "$sector", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}]
        rows = await self._c.aggregate(pipeline).to_list(20)
        return [{"sector": r["_id"], "count": r["count"]} for r in rows]

    async def count(self): return await self._c.count_documents({})
    async def delete_all(self): await self._c.delete_many({})

    async def insert_many(self, stocks):
        if not stocks: return 0
        result = await self._c.insert_many(stocks)
        return len(result.inserted_ids)

    async def update_fields(self, symbol, data):
        r = await self._c.update_one({"symbol": symbol}, {"$set": data})
        return r.modified_count


class MongoSettingsRepo(SettingsRepo):
    def __init__(self, col): self._c = col

    async def get(self): return await self._c.find_one({"id": "main_settings"}, _P)

    async def upsert(self, data):
        await self._c.update_one(
            {"id": "main_settings"},
            {"$set": data, "$unset": {"upstox_api_key": "", "upstox_api_secret": "", "upstox_access_token": ""}},
            upsert=True,
        )


class MongoTradeRecommendationsRepo(TradeRecommendationsRepo):
    def __init__(self, col): self._c = col

    async def get_many(self, filter, limit=200):
        return await self._c.find(filter, _P).sort("created_at", -1).to_list(limit)

    async def get_one(self, rec_id): return await self._c.find_one({"id": rec_id}, _P)
    async def get_one_by(self, filter): return await self._c.find_one(filter, _P)
    async def insert(self, data): await self._c.insert_one(data)

    async def update(self, rec_id, data):
        await self._c.update_one({"id": rec_id}, {"$set": data})

    async def update_many(self, filter, data):
        r = await self._c.update_many(filter, {"$set": data})
        return r.modified_count

    async def delete_many(self, filter):
        r = await self._c.delete_many(filter)
        return r.deleted_count

    async def count(self, filter): return await self._c.count_documents(filter)


class MongoPortfolioRepo(PortfolioRepo):
    def __init__(self, col): self._c = col

    async def get_many(self, trade_mode): return await self._c.find({"trade_mode": trade_mode}, _P).to_list(100)
    async def get_one(self, symbol, trade_mode): return await self._c.find_one({"stock_symbol": symbol, "trade_mode": trade_mode}, _P)
    async def insert(self, data): await self._c.insert_one(data)

    async def update(self, symbol, trade_mode, data):
        await self._c.update_one({"stock_symbol": symbol, "trade_mode": trade_mode}, {"$set": data})

    async def delete(self, symbol, trade_mode):
        await self._c.delete_one({"stock_symbol": symbol, "trade_mode": trade_mode})

    async def get_sector_breakdown(self, trade_mode):
        pipeline = [
            {"$match": {"trade_mode": trade_mode}},
            {"$group": {"_id": "$sector", "total_value": {"$sum": "$current_value"}, "count": {"$sum": 1}}},
            {"$sort": {"total_value": -1}},
        ]
        rows = await self._c.aggregate(pipeline).to_list(20)
        return [{"sector": r["_id"], "value": r["total_value"], "count": r["count"]} for r in rows]


class MongoTradeHistoryRepo(TradeHistoryRepo):
    def __init__(self, col): self._c = col

    async def get_many(self, trade_mode, limit=50):
        return await self._c.find({"trade_mode": trade_mode}, _P).sort("executed_at", -1).to_list(limit)

    async def insert(self, data): await self._c.insert_one(data)
    async def count(self, filter): return await self._c.count_documents(filter)

    async def sum_total_value(self, trade_mode):
        pipeline = [{"$match": {"trade_mode": trade_mode}}, {"$group": {"_id": None, "total": {"$sum": "$total_value"}}}]
        rows = await self._c.aggregate(pipeline).to_list(1)
        return rows[0]["total"] if rows else 0.0


class MongoAnalysisHistoryRepo(AnalysisHistoryRepo):
    def __init__(self, col): self._c = col

    async def get_latest(self, symbol=None):
        f = {"stock_symbol": symbol} if symbol else {}
        return await self._c.find_one(f, _P, sort=[("created_at", -1)])

    async def get_many(self, limit=20):
        return await self._c.find({}, {**_P, "analysis": 0}).sort("created_at", -1).to_list(limit)

    async def get_recent_summary(self, limit=8):
        proj = {**_P, "stock_symbol": 1, "confidence_score": 1, "trade_horizon": 1, "source": 1, "created_at": 1, "analysis_type": 1}
        return await self._c.find({}, proj).sort("created_at", -1).to_list(limit)

    async def insert(self, data): await self._c.insert_one(data)

    async def count_since(self, date_prefix):
        return await self._c.count_documents({"created_at": {"$gte": date_prefix}})


class MongoAgentSessionsRepo(AgentSessionsRepo):
    def __init__(self, col): self._c = col

    async def get_by_id(self, session_id): return await self._c.find_one({"session_id": session_id}, _P)

    async def get_latest_today(self, date):
        return await self._c.find_one({"date": date}, _P, sort=[("created_at", -1)])

    async def get_many(self, limit=30):
        proj = {**_P, "session_id": 1, "date": 1, "created_at": 1, "updated_at": 1, "context": 1}
        return await self._c.find({}, proj).sort("created_at", -1).to_list(limit)

    async def insert(self, data): await self._c.insert_one(data)

    async def replace(self, session_id, data):
        await self._c.replace_one({"session_id": session_id}, {k: v for k, v in data.items() if k != "_id"}, upsert=True)


class MongoCandleCacheRepo(CandleCacheRepo):
    def __init__(self, col): self._c = col

    async def get(self, symbol): return await self._c.find_one({"symbol": symbol}, _P)

    async def upsert(self, symbol, data):
        await self._c.update_one({"symbol": symbol}, {"$set": {**data, "symbol": symbol}}, upsert=True)


class MongoScreenerResultsRepo(ScreenerResultsRepo):
    def __init__(self, col): self._c = col

    async def get_latest(self): return await self._c.find_one({}, _P, sort=[("scan_time", -1)])
    async def insert(self, data): await self._c.insert_one(data)
    async def delete_all(self): await self._c.delete_many({})


class MongoSandboxAccountRepo(SandboxAccountRepo):
    def __init__(self, col): self._c = col

    async def get(self): return await self._c.find_one({"id": "sandbox_account"}, _P)
    async def insert(self, data): await self._c.insert_one(data)
    async def update(self, data): await self._c.update_one({"id": "sandbox_account"}, {"$set": data})
    async def delete_all(self): await self._c.delete_many({})


class MongoSandboxHoldingsRepo(SandboxHoldingsRepo):
    def __init__(self, col): self._c = col

    async def get_all(self): return await self._c.find({}, _P).to_list(100)

    async def get_by_symbol_and_type(self, symbol, product_type=None):
        f = {"stock_symbol": symbol}
        if product_type:
            f["product_type"] = product_type
        return await self._c.find_one(f, _P)

    async def get_by_product_type(self, product_type):
        return await self._c.find({"product_type": product_type}, _P).to_list(100)

    async def insert(self, data): await self._c.insert_one(data)
    async def update(self, holding_id, data): await self._c.update_one({"id": holding_id}, {"$set": data})
    async def delete(self, holding_id): await self._c.delete_one({"id": holding_id})
    async def delete_all(self): await self._c.delete_many({})


class MongoSandboxTradesRepo(SandboxTradesRepo):
    def __init__(self, col): self._c = col

    async def get_all(self, limit=1000): return await self._c.find({}, _P).sort("exited_at", -1).to_list(limit)
    async def insert(self, data): await self._c.insert_one(data)
    async def delete_all(self): await self._c.delete_many({})


class MongoSchedulerConfigRepo(SchedulerConfigRepo):
    def __init__(self, col): self._c = col

    async def get(self): return await self._c.find_one({"id": "scheduler_config"}, _P)
    async def upsert(self, data): await self._c.update_one({"id": "scheduler_config"}, {"$set": data}, upsert=True)


class MongoSchedulerLogsRepo(SchedulerLogsRepo):
    def __init__(self, col): self._c = col

    async def insert(self, data): await self._c.insert_one(data)
    async def update(self, log_id, data): await self._c.update_one({"id": log_id}, {"$set": data})
    async def get_many(self, limit=20): return await self._c.find({}, _P).sort("started_at", -1).to_list(limit)


class MongoRepos(Repos):
    def __init__(self, db):
        self.stocks = MongoStocksRepo(db.stocks)
        self.settings = MongoSettingsRepo(db.settings)
        self.trade_recommendations = MongoTradeRecommendationsRepo(db.trade_recommendations)
        self.portfolio = MongoPortfolioRepo(db.portfolio)
        self.trade_history = MongoTradeHistoryRepo(db.trade_history)
        self.analysis_history = MongoAnalysisHistoryRepo(db.analysis_history)
        self.agent_sessions = MongoAgentSessionsRepo(db.agent_sessions)
        self.candle_cache = MongoCandleCacheRepo(db.candle_cache)
        self.screener_results = MongoScreenerResultsRepo(db.screener_results)
        self.sandbox_account = MongoSandboxAccountRepo(db.sandbox_account)
        self.sandbox_holdings = MongoSandboxHoldingsRepo(db.sandbox_holdings)
        self.sandbox_trades = MongoSandboxTradesRepo(db.sandbox_trades)
        self.scheduler_config = MongoSchedulerConfigRepo(db.scheduler_config)
        self.scheduler_logs = MongoSchedulerLogsRepo(db.scheduler_logs)
        self._db = db

    async def ping(self):
        await self._db.command("ping")
