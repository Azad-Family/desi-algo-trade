"""API routes for the conversational trading agent."""

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from repositories import repos
from models import AgentSession
from agent_orchestrator import process_message

logger = logging.getLogger(__name__)

agent_router = APIRouter(prefix="/api/agent")


class UserMessage(BaseModel):
    message: str
    session_id: Optional[str] = None


async def _get_or_create_session(session_id: Optional[str] = None) -> dict:
    """Load today's session or create a new one.

    If session_id is given, load that specific session.
    Otherwise load the most recent session for today's date.
    If none exists, create a fresh one.
    """
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if session_id:
        doc = await repos.agent_sessions.get_by_id(session_id)
        if doc:
            return doc

    doc = await repos.agent_sessions.get_latest_today(today)
    if doc:
        return doc

    session = AgentSession(date=today)
    session_dict = session.model_dump()
    await repos.agent_sessions.insert(session_dict)
    return session_dict


async def _persist_session(session: dict):
    session["updated_at"] = datetime.now(timezone.utc).isoformat()
    await repos.agent_sessions.replace(session["session_id"], session)


@agent_router.post("/message")
async def send_message(body: UserMessage):
    """Send a message to the agent and get a structured response."""
    if not body.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    session = await _get_or_create_session(body.session_id)

    now = datetime.now(timezone.utc).isoformat()
    user_msg = {"role": "user", "blocks": [{"type": "text", "content": body.message}], "timestamp": now}
    session.setdefault("messages", []).append(user_msg)

    response_blocks = await process_message(body.message, session)

    agent_msg = {"role": "agent", "blocks": response_blocks, "timestamp": datetime.now(timezone.utc).isoformat()}
    session["messages"].append(agent_msg)

    await _persist_session(session)

    return {
        "session_id": session["session_id"],
        "blocks": response_blocks,
        "context": session.get("context", {}),
    }


@agent_router.get("/session/current")
async def get_current_session():
    """Get today's active session with full message history."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    doc = await repos.agent_sessions.get_latest_today(today)
    if not doc:
        session = AgentSession(date=today)
        doc = session.model_dump()
        await repos.agent_sessions.insert(doc)
    return doc


@agent_router.get("/sessions")
async def list_sessions(limit: int = 30):
    """List past agent sessions (most recent first)."""
    sessions = await repos.agent_sessions.get_many(limit)

    result = []
    for s in sessions:
        msg_count = len(s.get("messages", []))  # not projected, so 0 here
        result.append({
            "session_id": s["session_id"],
            "date": s["date"],
            "created_at": s.get("created_at", ""),
            "updated_at": s.get("updated_at", ""),
            "focus": s.get("context", {}).get("user_focus", ""),
            "sectors": s.get("context", {}).get("sectors", []),
            "shortlisted_stocks": s.get("context", {}).get("shortlisted_stocks", []),
        })
    return result


@agent_router.post("/session/new")
async def create_new_session():
    """Force-start a fresh session (even if one exists today)."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    session = AgentSession(date=today)
    doc = session.model_dump()
    await repos.agent_sessions.insert(doc)
    return doc


@agent_router.get("/status")
async def get_agent_status():
    """Return live status and recent activity for all agents."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    today_iso_prefix = today + "T"

    session = await repos.agent_sessions.get_latest_today(today)
    orchestrator = {
        "messages_today": len(session.get("messages", [])) if session else 0,
        "focus": session.get("context", {}).get("user_focus", "") if session else "",
        "sectors": session.get("context", {}).get("sectors", []) if session else [],
        "shortlisted": session.get("context", {}).get("shortlisted_stocks", []) if session else [],
        "analyzed": session.get("context", {}).get("analyzed_stocks", []) if session else [],
    }

    analyses_today = await repos.analysis_history.count_since(today_iso_prefix)
    recent_analyses = await repos.analysis_history.get_recent_summary(8)

    pending_buys = await repos.trade_recommendations.count({"action": "BUY", "status": "pending"})
    recent_buys = await repos.trade_recommendations.get_many({"action": "BUY"}, limit=8)

    pending_sells = await repos.trade_recommendations.count({"action": "SELL", "status": "pending"})
    recent_sells = await repos.trade_recommendations.get_many({"action": "SELL"}, limit=8)

    return {
        "orchestrator": orchestrator,
        "stock_analyst": {
            "analyses_today": analyses_today,
            "recent": recent_analyses,
        },
        "buy_signal": {
            "pending": pending_buys,
            "recent": recent_buys,
        },
        "sell_signal": {
            "pending": pending_sells,
            "recent": recent_sells,
        },
    }
