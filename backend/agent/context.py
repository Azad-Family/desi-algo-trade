"""Session context management for the conversational agent.

Migration source: agent_orchestrator.py (session context tracking)
"""
from typing import Dict, Any, Optional


class SessionContext:
    """Holds per-session conversation state."""

    def __init__(self):
        self._sessions: Dict[str, Any] = {}

    def get(self, session_id: str) -> Optional[Dict]:
        return self._sessions.get(session_id)

    def update(self, session_id: str, data: Dict) -> None:
        if session_id not in self._sessions:
            self._sessions[session_id] = {}
        self._sessions[session_id].update(data)

    def clear(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)


# TODO: migrate session context tracking from agent_orchestrator.py
