"""Conversational agent endpoints — thin controllers, no business logic.

Migration source: agent_routes.py
  - POST /agent/message
  - GET  /agent/history
  - DELETE /agent/history
"""
from fastapi import APIRouter, Depends
from dependencies import get_repos

router = APIRouter(prefix="/agent", tags=["agent"])

# TODO: migrate handlers from agent_routes.py
