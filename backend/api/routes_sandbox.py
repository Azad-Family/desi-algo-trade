"""Sandbox, screener, and scheduler endpoints — thin controllers, no business logic.

Migration source: sandbox_routes.py
  - Sandbox paper trading routes
  - Screener routes
  - Scheduler control routes
"""
from fastapi import APIRouter, Depends
from dependencies import get_repos

router = APIRouter(tags=["sandbox"])

# TODO: migrate handlers from sandbox_routes.py
