"""Database configuration — supports MongoDB and PostgreSQL via DB_BACKEND env var."""
import os
import logging
from dotenv import load_dotenv

logger = logging.getLogger(__name__)
load_dotenv()

DB_BACKEND = os.getenv("DB_BACKEND", "mongodb").lower()

# ─── MongoDB ───────────────────────────────────────────────────────────────────
mongo_client = None
mongo_db = None

if DB_BACKEND == "mongodb":
    from motor.motor_asyncio import AsyncIOMotorClient
    MONGO_URL = os.getenv("MONGO_URL")
    DB_NAME = os.getenv("DB_NAME", "trading_db")
    if not MONGO_URL:
        raise ValueError("MONGO_URL must be set when DB_BACKEND=mongodb")
    mongo_client = AsyncIOMotorClient(MONGO_URL)
    mongo_db = mongo_client[DB_NAME]
    logger.info(f"MongoDB backend: {DB_NAME}")

# ─── PostgreSQL ────────────────────────────────────────────────────────────────
pg_engine = None
pg_session_factory = None

if DB_BACKEND == "postgres":
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
    POSTGRES_URL = os.getenv("POSTGRES_URL")
    if not POSTGRES_URL:
        raise ValueError("POSTGRES_URL must be set when DB_BACKEND=postgres. Example: postgresql+asyncpg://user:pass@localhost/trading_db")
    pg_engine = create_async_engine(POSTGRES_URL, echo=False, pool_pre_ping=True)
    pg_session_factory = async_sessionmaker(pg_engine, class_=AsyncSession, expire_on_commit=False)
    logger.info("PostgreSQL backend configured")


async def init_db():
    """Create PostgreSQL tables on first run (no-op for MongoDB)."""
    if DB_BACKEND == "postgres" and pg_engine:
        from db.pg_models import Base
        async with pg_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("PostgreSQL tables created/verified")


async def close_db():
    """Close all database connections."""
    if mongo_client:
        mongo_client.close()
        logger.info("MongoDB connection closed")
    if pg_engine:
        await pg_engine.dispose()
        logger.info("PostgreSQL connection closed")
