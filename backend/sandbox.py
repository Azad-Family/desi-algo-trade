"""Backward-compatibility shim — all logic has moved to services/sandbox_service.py."""
from services.sandbox_service import (  # noqa: F401
    STARTING_CAPITAL,
    IST,
    INTRADAY_SQUAREOFF_TIME,
    upstox_client,
    get_or_create_account,
    execute_sandbox_entry,
    execute_sandbox_exit,
    squareoff_intraday_positions,
    check_sandbox_exits,
    update_sandbox_prices,
    reset_sandbox,
    get_strategy_insights,
)
