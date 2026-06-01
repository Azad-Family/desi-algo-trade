"""Backward-compatibility shim — all logic has moved to db/database.py."""
from db.database import (  # noqa: F401
    DB_BACKEND,
    mongo_client, mongo_db,
    pg_engine, pg_session_factory,
    init_db, close_db,
)
