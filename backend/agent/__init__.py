"""Conversational agent — intent classification and message handling."""
import logging
from typing import Any, Dict, List

from agent.intent_classifier import classify_intent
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

logger = logging.getLogger(__name__)


async def process_message(
    user_text: str, session: Dict[str, Any]
) -> List[Dict[str, Any]]:
    """Process a user message and return a list of response blocks."""
    ctx = session.get("context", {})

    intent_data = await classify_intent(user_text, ctx)
    intent = intent_data.get("intent", "question")
    logger.info(f"Intent: {intent} | Symbols: {intent_data.get('symbols')} | Detail: {intent_data.get('detail')}")

    lower = user_text.lower()
    if intent == "portfolio" and any(w in lower for w in ["sell", "scan", "exit", "cut"]):
        return await handle_portfolio_sell_scan(ctx)

    if intent == "briefing":
        return await handle_briefing(ctx)
    elif intent == "set_focus":
        return await handle_set_focus(user_text, intent_data, ctx)
    elif intent == "discover":
        return await handle_discover(user_text, intent_data, ctx)
    elif intent == "analyze":
        return await handle_analyze(intent_data.get("symbols", []), ctx)
    elif intent == "signal":
        return await handle_signal(intent_data.get("symbols", []), ctx)
    elif intent == "approve":
        return await handle_approve(user_text, intent_data, ctx)
    elif intent == "reject":
        return await handle_reject(user_text, intent_data, ctx)
    elif intent == "portfolio":
        return await handle_portfolio(ctx)
    else:
        return await handle_question(user_text, ctx)
