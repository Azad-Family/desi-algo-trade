"""Backward-compatibility re-export — logic lives in agent/ package."""
from agent import process_message
from agent.intent_classifier import classify_intent, _fast_classify
from agent.handlers import (
    handle_briefing,
    handle_set_focus,
    handle_discover,
    handle_analyze,
    handle_signal,
    handle_approve,
    handle_reject,
    handle_portfolio,
    handle_portfolio_sell_scan,
    handle_question,
)

__all__ = [
    "process_message",
    "classify_intent",
    "_fast_classify",
    "handle_briefing",
    "handle_set_focus",
    "handle_discover",
    "handle_analyze",
    "handle_signal",
    "handle_approve",
    "handle_reject",
    "handle_portfolio",
    "handle_portfolio_sell_scan",
    "handle_question",
]
