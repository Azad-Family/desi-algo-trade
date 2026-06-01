
# Backend Refactoring Guide

## Current State

The backend is a **FastAPI monolithic application** (~8,500 lines across 22 files) with a partially-applied repository pattern. Key pain points:

| File | Lines | Issue |
|------|-------|-------|
| `routes.py` | 1,474 | God file — routes, business logic, and direct `db` calls mixed |
| `indicators.py` | 747 | Single-file technical analysis — could be a package |
| `ai_engine.py` | 557 | Model management + AI logic + response parsing all in one |
| `agent_orchestrator.py` | 1,018 | Intent classification + 10 handlers in one file |
| `scheduler.py` | 394 | Scheduler loop + trade classification + scan logic combined |
| `routes.py` | — | Direct `db` calls still present alongside `repos` (incomplete migration) |
| — | — | Business logic in route handlers instead of service layer |
| — | — | Circular imports avoided via lazy imports (code smell) |

---

## Target Architecture

```
backend/
├── main.py                          # Entry point (was server.py)
├── config.py                        # Centralized configuration
├── dependencies.py                  # FastAPI dependency injection
│
├── api/                             # API layer (thin controllers)
│   ├── __init__.py
│   ├── routes_stocks.py             # Stock CRUD endpoints (from routes.py)
│   ├── routes_analysis.py           # AI analysis + signals (from routes.py)
│   ├── routes_portfolio.py          # Portfolio endpoints (from routes.py)
│   ├── routes_settings.py           # Settings + dashboard (from routes.py)
│   ├── routes_agent.py              # Conversational agent (from agent_routes.py)
│   └── routes_sandbox.py            # Sandbox + screener + scheduler (from sandbox_routes.py)
│
├── services/                        # Business logic layer
│   ├── __init__.py
│   ├── analysis_service.py          # AI analysis orchestration (from ai_engine.py)
│   ├── signal_service.py            # Trade signal generation + validation
│   ├── portfolio_service.py         # Portfolio logic (from routes.py helpers)
│   ├── sandbox_service.py           # Paper trading engine (from sandbox.py)
│   ├── scheduler_service.py         # Automated pipeline (from scheduler.py)
│   ├── screener_service.py          # Technical screener (from screener.py)
│   ├── candle_service.py            # Candle cache management (from candle_cache.py)
│   ├── market_data_service.py       # Upstox quotes + historical (from trading.py)
│   └── order_service.py             # Order placement + validation (from trading.py)
│
├── agent/                           # Conversational agent (was agent_orchestrator.py)
│   ├── __init__.py
│   ├── intent_classifier.py         # Intent classification (fast + Gemini fallback)
│   ├── handlers.py                  # One handler per intent, extracted from orchestrator
│   └── context.py                   # Session context management
│
├── ai/                              # AI/LLM layer
│   ├── __init__.py
│   ├── model_manager.py             # Model selection + fallback + cooldown
│   ├── gemini_client.py             # Gemini API wrapper
│   ├── prompts.py                   # Prompt templates (already separate)
│   └── response_parser.py           # Parse + validate AI responses
│
├── analysis/                        # Technical analysis (was indicators.py)
│   ├── __init__.py
│   ├── indicators.py                # Indicator computation
│   ├── scorecard.py                 # Signal scoring (from indicators.py)
│   └── constraints.py              # Trade constraints (from indicators.py)
│
├── models/                          # Domain models
│   ├── __init__.py
│   ├── enums.py                     # All enums (from models.py)
│   ├── stock.py                     # Stock models (from models.py)
│   ├── trade.py                     # Trade models (from models.py)
│   ├── portfolio.py                 # Portfolio models (from models.py)
│   ├── sandbox.py                   # Sandbox models (from models.py)
│   ├── agent.py                     # Agent models (from models.py)
│   └── scheduler.py                 # Scheduler models (from models.py)
│
├── repositories/                    # Data access (already done, keep as-is)
│   ├── __init__.py
│   ├── base.py
│   ├── mongo_repos.py
│   └── pg_repos.py
│
├── db/                              # Database infrastructure
│   ├── __init__.py
│   ├── database.py                  # Connection management (from database.py)
│   └── pg_models.py                 # SQLAlchemy ORM models
│
├── core/                            # Cross-cutting concerns
│   ├── __init__.py
│   ├── exceptions.py                # Custom exception classes
│   └── logging.py                   # Logging configuration
│
├── stock_data.py                    # Stock universe data
├── stock_init.py                    # Stock initialization utility
├── trading.py                       # Upstox client (legacy — extract into services/)
├── server_old.py                    # DELETE after refactor
└── requirements.txt
```

---

## Refactoring Steps

### Phase 1: Foundation — Configuration & Dependencies

**1. Create `config.py`**

Centralize all environment variables into a Pydantic `Settings` class.

```python
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    db_backend: str = "mongodb"
    mongo_uri: str = "mongodb://localhost:27017"
    pg_dsn: str = "postgresql+asyncpg://..."
    upstox_api_key: str = ""
    upstox_api_secret: str = ""
    upstox_redirect_uri: str = ""
    gemini_api_key: str = ""
    cors_origins: str = "http://localhost:5173"
    # ... all other env vars

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}
```

- Replace all `os.getenv()` calls across the codebase with `settings.xxx`
- Pass `settings` via FastAPI `app.state` or dependency injection

**2. Create `dependencies.py`**

```python
from fastapi import Request, Depends
from repositories import repos
from trading import UpstoxClient

def get_repos(request: Request):
    return request.app.state.repos

def get_upstox(request: Request):
    return request.app.state.upstox_client

def get_settings(request: Request):
    return request.app.state.settings
```

---

### Phase 2: Split `routes.py` into Service + API Layers

**3. Extract services**
- Create `services/portfolio_service.py` — move `_get_upstox_portfolio()`, `update_portfolio()` here
- Create `services/market_data_service.py` — move `_get_technical_data()` here
- Create `services/analysis_service.py` — move analysis orchestration logic here
- Create `services/signal_service.py` — move recommendation logic here

Each service:
- Accepts `repos`, `upstox_client`, etc. via constructor or function parameters
- Raises custom exceptions (defined in `core/exceptions.py`)
- Returns domain models, never raw dicts

**4. Split routes into separate files**
- `api/routes_stocks.py` — stock CRUD
- `api/routes_analysis.py` — analyze, recommend
- `api/routes_portfolio.py` — portfolio, trade history
- `api/routes_settings.py` — settings, dashboard

Each route file is **thin** — it validates the request, calls a service, formats the response.

**5. Eliminate direct `db` calls in routes**
Every database operation goes through `repos.*` — no more `db.collection.update_one()`.

---

### Phase 3: Decompose AI & Agent Layers

**6. Split `ai_engine.py`**
- `ai/model_manager.py` — `_ModelManager`, model priority, cooldown
- `ai/gemini_client.py` — `_get_gemini_client()`, `_call_gemini()`
- `ai/response_parser.py` — regex parsing, confidence extraction, validation
- `ai/prompts.py` — already separate, stays

**7. Split `agent_orchestrator.py`**
- `agent/intent_classifier.py` — `classify_intent()`, `_fast_classify()`
- `agent/handlers.py` — one class or function per intent type
- `agent/context.py` — session context tracking
- Keep `process_message()` as the orchestration entry point in `__init__.py`

**8. Split `indicators.py`**
- `analysis/indicators.py` — `compute_indicators()`
- `analysis/scorecard.py` — `compute_signal_scorecard()`
- `analysis/constraints.py` — `compute_trade_constraints()`
- Keep `format_indicators_for_prompt()` with indicators or move to a formatter

---

### Phase 4: Clean Up Business Logic

**9. Split `scheduler.py`**
- `services/scheduler_service.py` — scheduler loop, monitor loop
- Move `_classify_trade()` to `services/signal_service.py`
- Move `_scan_cnc_exits()` to `services/portfolio_service.py`

**10. Split `sandbox.py`**
- Already mostly a service, just rename to `services/sandbox_service.py`

**11. Split `trading.py`**
- `services/market_data_service.py` — quotes, historical candles, instrument master
- `services/order_service.py` — place order, funds, holdings, positions

---

### Phase 5: Cross-Cutting

**12. Create `core/exceptions.py`**
```python
class StockNotFoundError(Exception): ...
class AnalysisFailedError(Exception): ...
class OrderFailedError(Exception): ...
class SandboxError(Exception): ...
```

**13. Normalize imports**
- All imports use the new package structure
- No lazy imports inside functions
- Services import repos and other services directly

**14. Remove dead code**
- Delete `server_old.py`

**15. Add unit tests**
- `tests/test_indicators.py` — pure function tests
- `tests/test_services.py` — service tests with mocked repos
- `tests/test_api.py` — integration tests with TestClient

---

## Key Principles to Follow

| Principle | How to Apply |
|-----------|-------------|
| **Single Responsibility** | Each file does one thing. Routes don't compute business logic. |
| **Separation of Concerns** | API layer (routes) → Service layer (business logic) → Repository layer (data access) |
| **Dependency Inversion** | Services depend on repository abstractions, not concrete DB implementations |
| **Thin Controllers** | Routes: validate input → call service → format response. No business logic. |
| **Fat Models** | Domain logic lives in service classes, not in route files |
| **No Circular Imports** | Services import repos; routes import services; never the other way |
| **Repository Pattern (complete)** | Every DB access goes through `repos.*`. No raw `db` calls anywhere. |


---

## Migration Strategy

1. **Do it incrementally** — don't stop development for a big-bang rewrite
2. **Start with config + dependencies** (Phase 1) — least risk, enables everything else
3. **Extract services first** (Phase 2, step 3) — move business logic out of routes into pure functions
4. **Then split route files** (Phase 2, step 4) — now routes are thin wrappers
5. **Decompose AI/agent** (Phase 3) — independent of route changes
6. **Clean up remaining** (Phase 4-5)

Each step should produce a working application. Use `git` extensively — small, focused commits per step.
