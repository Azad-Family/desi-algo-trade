"""SQLAlchemy ORM models for PostgreSQL backend."""
from sqlalchemy import (
    Boolean, Column, Float, Integer, String, Text, BigInteger, JSON
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class StockRow(Base):
    __tablename__ = "stocks"
    id = Column(String, primary_key=True)
    symbol = Column(String, unique=True, nullable=False, index=True)
    name = Column(String, nullable=False)
    sector = Column(String)
    exchange = Column(String, default="NSE")
    isin = Column(String)
    current_price = Column(Float, default=0.0)
    change_percent = Column(Float, default=0.0)
    volume = Column(BigInteger, default=0)
    market_cap = Column(Float)
    pe_ratio = Column(Float)
    updated_at = Column(String)


class SettingsRow(Base):
    __tablename__ = "settings"
    id = Column(String, primary_key=True, default="main_settings")
    max_trade_value = Column(Float, default=100000.0)
    max_position_size = Column(Integer, default=100)
    risk_per_trade_percent = Column(Float, default=2.0)
    auto_analysis_enabled = Column(Boolean, default=True)
    gemini_model = Column(String)
    updated_at = Column(String)


class TradeRecommendationRow(Base):
    __tablename__ = "trade_recommendations"
    id = Column(String, primary_key=True)
    stock_symbol = Column(String, nullable=False, index=True)
    stock_name = Column(String, nullable=False)
    sector = Column(String, default="")
    action = Column(String, nullable=False)
    quantity = Column(Integer)
    target_price = Column(Float)
    current_price = Column(Float)
    stop_loss = Column(Float)
    ai_reasoning = Column(Text)
    confidence_score = Column(Float)
    analysis_type = Column(String, default="hybrid")
    trade_horizon = Column(String, default="medium_term")
    horizon_rationale = Column(Text)
    product_type = Column(String, default="DELIVERY")
    key_signals = Column(JSON, default=dict)
    status = Column(String, default="pending", index=True)
    trade_mode = Column(String, default="live", index=True)
    created_at = Column(String, index=True)
    updated_at = Column(String)
    executed_at = Column(String)
    executed_price = Column(Float)


class PortfolioRow(Base):
    __tablename__ = "portfolio"
    id = Column(String, primary_key=True)
    stock_symbol = Column(String, nullable=False, index=True)
    stock_name = Column(String, nullable=False)
    quantity = Column(Integer)
    avg_buy_price = Column(Float)
    current_price = Column(Float, default=0.0)
    invested_value = Column(Float, default=0.0)
    current_value = Column(Float, default=0.0)
    pnl = Column(Float, default=0.0)
    pnl_percent = Column(Float, default=0.0)
    sector = Column(String)
    trade_mode = Column(String, default="simulated", index=True)
    trade_horizon = Column(String)
    target_price = Column(Float)
    stop_loss = Column(Float)
    bought_at = Column(String)
    ai_recommendation_id = Column(String)
    updated_at = Column(String)


class TradeHistoryRow(Base):
    __tablename__ = "trade_history"
    id = Column(String, primary_key=True)
    stock_symbol = Column(String, nullable=False, index=True)
    stock_name = Column(String, nullable=False)
    action = Column(String, nullable=False)
    quantity = Column(Integer)
    price = Column(Float)
    total_value = Column(Float)
    status = Column(String)
    trade_mode = Column(String, default="simulated", index=True)
    executed_at = Column(String, index=True)
    order_id = Column(String)
    ai_recommendation_id = Column(String)


class AnalysisHistoryRow(Base):
    __tablename__ = "analysis_history"
    id = Column(String, primary_key=True)
    stock_symbol = Column(String, nullable=False, index=True)
    analysis = Column(Text)
    confidence_score = Column(Float)
    analysis_type = Column(String)
    trade_horizon = Column(String)
    key_signals = Column(JSON, default=dict)
    mode = Column(String)
    source = Column(String)
    created_at = Column(String, index=True)


class AgentSessionRow(Base):
    __tablename__ = "agent_sessions"
    session_id = Column(String, primary_key=True)
    date = Column(String, index=True)
    messages = Column(JSON, default=list)
    context = Column(JSON, default=dict)
    created_at = Column(String, index=True)
    updated_at = Column(String)


class CandleCacheRow(Base):
    __tablename__ = "candle_cache"
    symbol = Column(String, primary_key=True)
    candles = Column(JSON, default=list)
    last_candle_date = Column(String)


class ScreenerResultRow(Base):
    __tablename__ = "screener_results"
    id = Column(String, primary_key=True)
    scan_time = Column(String, index=True)
    total_screened = Column(Integer, default=0)
    buy_candidates_count = Column(Integer, default=0)
    short_candidates_count = Column(Integer, default=0)
    threshold = Column(Float)
    buy_candidates = Column(JSON, default=list)
    short_candidates = Column(JSON, default=list)


class SandboxAccountRow(Base):
    __tablename__ = "sandbox_account"
    id = Column(String, primary_key=True, default="sandbox_account")
    starting_capital = Column(Float, default=100000.0)
    current_capital = Column(Float, default=100000.0)
    invested_value = Column(Float, default=0.0)
    current_value = Column(Float, default=0.0)
    total_pnl = Column(Float, default=0.0)
    total_pnl_pct = Column(Float, default=0.0)
    total_trades = Column(Integer, default=0)
    winning_trades = Column(Integer, default=0)
    losing_trades = Column(Integer, default=0)
    win_rate = Column(Float, default=0.0)
    max_drawdown = Column(Float, default=0.0)
    best_trade_pnl = Column(Float, default=0.0)
    worst_trade_pnl = Column(Float, default=0.0)
    avg_trade_pnl = Column(Float, default=0.0)
    created_at = Column(String)
    updated_at = Column(String)


class SandboxHoldingRow(Base):
    __tablename__ = "sandbox_holdings"
    id = Column(String, primary_key=True)
    stock_symbol = Column(String, nullable=False, index=True)
    stock_name = Column(String)
    action = Column(String, default="BUY")
    product_type = Column(String, default="CNC")
    quantity = Column(Integer)
    entry_price = Column(Float)
    current_price = Column(Float, default=0.0)
    target_price = Column(Float)
    stop_loss = Column(Float)
    pnl = Column(Float, default=0.0)
    pnl_pct = Column(Float, default=0.0)
    sector = Column(String, default="")
    ai_reasoning = Column(Text, default="")
    confidence_score = Column(Float, default=0.0)
    trade_horizon = Column(String, default="short_term")
    entered_at = Column(String)


class SandboxTradeRow(Base):
    __tablename__ = "sandbox_trades"
    id = Column(String, primary_key=True)
    stock_symbol = Column(String, nullable=False, index=True)
    stock_name = Column(String)
    action = Column(String)
    product_type = Column(String, default="CNC")
    entry_price = Column(Float)
    exit_price = Column(Float)
    quantity = Column(Integer)
    pnl = Column(Float)
    pnl_pct = Column(Float)
    holding_duration_hours = Column(Float, default=0.0)
    target_price = Column(Float)
    stop_loss = Column(Float)
    exit_reason = Column(String, default="")
    ai_reasoning = Column(Text, default="")
    confidence_score = Column(Float, default=0.0)
    entered_at = Column(String)
    exited_at = Column(String, index=True)


class SchedulerConfigRow(Base):
    __tablename__ = "scheduler_config"
    id = Column(String, primary_key=True, default="scheduler_config")
    enabled = Column(Boolean, default=False)
    scan_time = Column(String, default="09:20")
    exit_scan_time = Column(String, default="15:00")
    max_positions = Column(Integer, default=5)
    max_trade_value = Column(Float, default=20000.0)
    min_screener_score = Column(Float, default=30.0)
    auto_execute_sandbox = Column(Boolean, default=True)
    screener_concurrency = Column(Integer, default=5)
    updated_at = Column(String)


class SchedulerLogRow(Base):
    __tablename__ = "scheduler_logs"
    id = Column(String, primary_key=True)
    started_at = Column(String, index=True)
    phase = Column(String)
    status = Column(String)
    result = Column(JSON)
    error = Column(String)
    completed_at = Column(String)
