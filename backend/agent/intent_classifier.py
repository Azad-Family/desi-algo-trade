"""Intent classification — fast keyword matching with Gemini fallback."""
import json
import logging
import re
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def _fast_classify(message: str) -> Optional[Dict[str, Any]]:
    """Keyword-based pre-classifier to avoid Gemini call for obvious intents."""
    lower = message.lower().strip()

    if any(w in lower for w in ["good morning", "morning briefing", "what's happening", "market update", "start"]):
        return {"intent": "briefing", "symbols": [], "sectors": [], "themes": [], "detail": message}
    if any(w in lower for w in ["portfolio", "my holdings", "my positions", "how are my stocks"]):
        return {"intent": "portfolio", "symbols": [], "sectors": [], "themes": [], "detail": message}
    if any(w in lower for w in ["approve all", "execute all"]):
        return {"intent": "approve", "symbols": [], "sectors": [], "themes": [], "detail": message}
    if any(w in lower for w in ["reject all", "pass on all", "skip all"]):
        return {"intent": "reject", "symbols": [], "sectors": [], "themes": [], "detail": message}

    approve_match = re.match(r"^(?:approve|execute|go ahead with)\s+(\w+)", lower)
    if approve_match:
        sym = approve_match.group(1).upper()
        return {"intent": "approve", "symbols": [sym], "sectors": [], "themes": [], "detail": message}
    reject_match = re.match(r"^(?:reject|skip|pass on)\s+(\w+)", lower)
    if reject_match:
        sym = reject_match.group(1).upper()
        return {"intent": "reject", "symbols": [sym], "sectors": [], "themes": [], "detail": message}

    analyze_match = re.match(r"^(?:analyze|analyse|research|check|look at)\s+(.+)", lower)
    if analyze_match:
        raw = analyze_match.group(1)
        syms = [s.strip().upper() for s in re.split(r"[,\s]+and\s+|[,\s]+", raw) if s.strip()]
        if syms:
            return {"intent": "analyze", "symbols": syms, "sectors": [], "themes": [], "detail": message}

    signal_match = re.match(r"^(?:generate\s+)?(?:signal|signals|recommendation)s?\s+(?:for\s+)?(.+)", lower)
    if signal_match:
        raw = signal_match.group(1)
        syms = [s.strip().upper() for s in re.split(r"[,\s]+and\s+|[,\s]+", raw) if s.strip()]
        if syms:
            return {"intent": "signal", "symbols": syms, "sectors": [], "themes": [], "detail": message}

    return None


async def classify_intent(message: str, session_context: Dict[str, Any]) -> Dict[str, Any]:
    """Classify user message intent using fast keyword match, falling back to Gemini."""
    fast = _fast_classify(message)
    if fast:
        return fast

    from ai.gemini_client import _get_gemini_client, _call_gemini
    from prompts import INTENT_CLASSIFIER_PROMPT

    client = _get_gemini_client()
    if not client:
        return {"intent": "question", "symbols": [], "sectors": [], "themes": [], "detail": message}

    ctx_summary = {
        "user_focus": session_context.get("user_focus", ""),
        "sectors": session_context.get("sectors", []),
        "shortlisted": session_context.get("shortlisted_stocks", []),
    }

    try:
        from google.genai.types import GenerateContentConfig

        prompt = f"""{INTENT_CLASSIFIER_PROMPT}

Conversation context: {json.dumps(ctx_summary)}
User message: {message}"""

        resp = _call_gemini(client, prompt, GenerateContentConfig(temperature=0.1))
        match = re.search(r"\{[\s\S]*\}", resp.text)
        if match:
            data = json.loads(match.group())
            data.setdefault("symbols", [])
            data.setdefault("sectors", [])
            data.setdefault("themes", [])
            return data
    except Exception as e:
        logger.error(f"Intent classification error: {e}")

    return {"intent": "question", "symbols": [], "sectors": [], "themes": [], "detail": message}
