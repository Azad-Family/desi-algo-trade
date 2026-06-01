"""Backward-compatibility shim — all logic has moved to services/scheduler_service.py."""
from services.scheduler_service import (  # noqa: F401
    run_daily_scan,
    start_scheduler,
    stop_scheduler,
    is_scheduler_running,
)
