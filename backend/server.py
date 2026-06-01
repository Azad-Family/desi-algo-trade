"""
AI Trading Agent - Main FastAPI Application

This is the entry point for the application. It orchestrates all the modules:
- database: MongoDB connection
- models: Pydantic models and enums
- stock_data: stock universe data
- ai_engine: AI analysis and recommendations
- trading: Upstox trading integration
- routes: all API endpoints
"""
import logging
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from config import settings as app_settings
from database import init_db, close_db
from repositories import repos
from trading import UpstoxClient
from api.routes_stocks import router as stocks_router
from api.routes_analysis import router as analysis_router
from api.routes_portfolio import router as portfolio_router
from api.routes_settings import router as settings_router
from api.routes_auth import router as auth_router
from agent_routes import agent_router
from sandbox_routes import sandbox_router
from stock_init import initialize_stocks, get_stock_count
from ai_engine import set_preferred_model
from scheduler import start_scheduler, stop_scheduler, is_scheduler_running

# Configure logging with console output
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),  # Console output
    ]
)
logger = logging.getLogger(__name__)
logger.info("🚀 AI Trading Agent Server Starting...")

# Create FastAPI app
app = FastAPI(
    title="AI Trading Agent - Indian Stocks",
    description="AI-powered stock analysis and trading for Indian markets",
    version="1.0.0"
)

# ============ STARTUP & SHUTDOWN EVENTS ============
@app.on_event("startup")
async def startup_event():
    """Initialize stocks on app startup if database is empty
    
    This runs ONCE on first boot:
    - Checks if stocks collection exists
    - If empty (stock_count == 0): deletes and loads 59 stocks
    - If exists: skips initialization, keeps existing data
    
    On subsequent boots: skips this entire block (count > 0)
    """
    try:
        # Expose singletons on app.state for dependency injection
        app.state.settings = app_settings
        app.state.repos = repos
        app.state.upstox_client = UpstoxClient()

        await init_db()

        stock_count = await get_stock_count()

        if stock_count == 0:
            # Only on FIRST startup (empty database)
            logger.info("Stock database is empty. Initializing with predefined stocks...")
            count = await initialize_stocks()
            logger.info(f"✓ Startup initialization complete: {count} stocks loaded")
        else:
            logger.info(f"✓ Stock database ready: {stock_count} stocks available")

        # Restore user's preferred Gemini model from DB
        db_settings = await repos.settings.get()
        if db_settings and db_settings.get("gemini_model"):
            set_preferred_model(db_settings["gemini_model"])
            logger.info(f"✓ Gemini model preference loaded: {db_settings['gemini_model']}")

        # Restore persisted Upstox live token if env var is absent
        upstox_client = app.state.upstox_client
        if not upstox_client.live_access_token and db_settings and db_settings.get("upstox_live_token"):
            upstox_client.set_live_token(db_settings["upstox_live_token"])
            logger.info("✓ Upstox live token restored from database")

        # Auto-start sandbox scheduler (daily scan + intraday monitor)
        scheduler_config = await repos.scheduler_config.get()
        should_start = not scheduler_config or scheduler_config.get("enabled", True)
        if should_start and not is_scheduler_running():
            await start_scheduler()
            logger.info("✓ Sandbox scheduler auto-started")

    except Exception as e:
        logger.error(f"✗ Startup initialization failed: {e}")


@app.on_event("shutdown")
async def shutdown_event():
    """Stop scheduler and close database connection on app shutdown"""
    if is_scheduler_running():
        await stop_scheduler()
    await close_db()


# ============ MIDDLEWARE ============
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=app_settings.cors_origins_list,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============ ROUTERS ============
app.include_router(stocks_router)
app.include_router(analysis_router)
app.include_router(portfolio_router)
app.include_router(settings_router)
app.include_router(auth_router)
app.include_router(agent_router)
app.include_router(sandbox_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "server:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info"
    )
