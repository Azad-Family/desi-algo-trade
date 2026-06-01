# Backend — Desi Algo Trade API

FastAPI application providing a conversational AI agent, stock universe, AI analysis, trade recommendations, portfolio management, sandbox paper trading, automated scheduling, and order execution via Upstox.

---

## Run

```bash
cd backend
pip install -r requirements.txt
# Configure .env (see below)
uvicorn server:app --reload --port 8000
```

- **Base URL**: http://localhost:8000
- **API prefix**: `/api` (e.g. http://localhost:8000/api/health)
- **Docs**: http://localhost:8000/docs (Swagger)

---

## Environment (`.env`)

Create a `.env` file in the `backend/` directory. Do not commit secrets.

| Variable | Required | Description |
|----------|----------|-------------|
| `DB_BACKEND` | No | `mongodb` or `postgres` (default: `mongodb`) |
| `MONGO_URL` | If MongoDB | MongoDB connection string |
| `DB_NAME` | No | Database name (default: `trading_db`) |
| `POSTGRES_URL` | If Postgres | PostgreSQL async connection string |
| `GOOGLE_GEMINI_KEY` | For AI | Google Gemini API key |
| `UPSTOX_USE_SANDBOX` | No | `true` = sandbox orders; `false` = live orders (default: `true`) |
| `UPSTOX_ACCESS_TOKEN` | Optional | Static live token — skip this if using the OAuth2 flow below |
| `UPSTOX_SANDBOX_ACCESS_TOKEN` | For sandbox | Sandbox token (used **only for orders** when `UPSTOX_USE_SANDBOX=true`) |
| `UPSTOX_CLIENT_ID` | For OAuth2 | Upstox app client ID (from developer.upstox.com) |
| `UPSTOX_CLIENT_SECRET` | For OAuth2 | Upstox app client secret |
| `UPSTOX_REDIRECT_URI` | For OAuth2 | Must match exactly what's registered in the Upstox Developer Portal (default: `http://127.0.0.1:8222/redirect`) |
| `CORS_ORIGINS` | No | Comma-separated allowed origins (default: `*`) |

---

## Upstox OAuth2 Token Flow

Instead of pasting a static `UPSTOX_ACCESS_TOKEN` in `.env`, use the fully automated OAuth2 flow available from the Settings page or directly via API.

### How it works

1. `POST /api/auth/upstox/start-oauth` — the backend starts a local TCP listener on the redirect port (e.g. 8222) and returns the Upstox login URL.
2. The user opens the login URL in their browser and approves on Upstox.
3. Upstox redirects to `UPSTOX_REDIRECT_URI` (e.g. `http://127.0.0.1:8222/redirect?code=XXX`).
4. The backend's listener intercepts the redirect, captures the auth code, and exchanges it for an access token automatically.
5. The browser tab shows **"Login successful! You can close this tab."**
6. The token is applied immediately to the live client (no restart) and persisted in the database.

Poll `GET /api/auth/upstox/oauth-status` to track progress: `idle → pending → complete | error`.

On each server restart, if `UPSTOX_ACCESS_TOKEN` is absent in `.env`, the last token from the database is restored automatically.

### Prerequisites

- Set `UPSTOX_CLIENT_ID`, `UPSTOX_CLIENT_SECRET` in `.env`.
- In the [Upstox Developer Portal](https://developer.upstox.com), register your app's **Redirect URL** (e.g. `http://127.0.0.1:8222/redirect`).
- `UPSTOX_REDIRECT_URI` in `.env` must match exactly.

### Upstox API behaviour

- **Market quotes** and **historical candle** APIs are not sandbox-enabled. The backend always uses the live token for these.
- **Order** APIs support sandbox; when `UPSTOX_USE_SANDBOX=true`, the backend uses the sandbox token for orders only.

---

## MongoDB Collections

| Collection | Description |
|------------|-------------|
| `stocks` | Stock universe (symbol, name, sector, current_price, change_percent). |
| `analysis_history` | AI analysis records (symbol, analysis text, confidence, trade_horizon, key_signals). |
| `trade_recommendations` | BUY/SELL/SHORT signals (status: pending → approved/rejected → executed). Scoped by `trade_mode`. |
| `portfolio` | Current holdings (symbol, quantity, avg price, P&L, trade_horizon, target/stop). Scoped by `trade_mode`. |
| `trade_history` | Executed trades (symbol, action, quantity, price, order_id). Scoped by `trade_mode`. |
| `settings` | Single document `id: "main_settings"` — risk params, Gemini model, persisted Upstox token. |
| `agent_sessions` | Chat sessions for the conversational agent (messages, context). |
| `candle_cache` | Incremental cache of historical OHLCV candles per symbol. |
| `screener_results` | Latest technical screener scores and rankings. |
| `scheduler_config` | Scheduler settings (enabled, scan_time, max_positions, etc.). |
| `sandbox_account` | Virtual paper trading account state (capital, P&L stats). |
| `sandbox_holdings` | Current sandbox positions. |
| `sandbox_trades` | Completed sandbox trade records. |

---

## Key Modules

| File | Role |
|------|------|
| `server.py` | FastAPI app entry; startup (stock init, model restore, Upstox token restore, scheduler auto-start), shutdown, CORS, router mounts. |
| `api/routes_auth.py` | Upstox OAuth2 flow — `start-oauth`, `oauth-status`, `exchange-code`, `webhook`. Automated redirect-listener on the configured port. |
| `trading.py` | `UpstoxClient` — market quotes, batch quotes, historical candles, order placement (live/sandbox), account funds/margin, DEMAT holdings, intraday positions. `set_live_token()` for runtime token updates. |
| `routes.py` | Core `/api` endpoints — stocks, AI analysis, recommendations, portfolio, funds, trades, settings, dashboard. All query endpoints are **mode-scoped** (sandbox/live). |
| `agent_orchestrator.py` | Conversational AI agent brain — intent classification with Gemini, handler dispatch (briefing, discover, analyze, signal, approve, portfolio, question). |
| `agent_routes.py` | `/api/agent` endpoints — session management, message send/receive. |
| `prompts.py` | Centralized Gemini prompt templates (system prompt, intent classifier, analysis, trade signal, sell signal, discovery, question). |
| `ai_engine.py` | Gemini API calls with model fallback on rate limits, response parsing (confidence, trade_horizon, key_signals, JSON payloads). |
| `indicators.py` | 20+ technical indicators from OHLCV: Supertrend, Pivot Points, CPR, Fibonacci, EMA/SMA, RSI, MACD, Bollinger, ATR, OBV, ADX, candlestick patterns, weighted signal scorecard. |
| `candle_cache.py` | Incremental MongoDB cache for historical candles — fetches ~1 year on first call, then appends new candles daily. |
| `screener.py` | Fast technical pre-screen: momentum, volume, Supertrend, Bollinger, pivots/Fibonacci scoring to rank stocks before AI analysis. |
| `sandbox.py` | Virtual paper trading engine — ₹1L virtual capital, CNC/intraday support, automated entry/exit, P&L tracking, strategy insights. |
| `sandbox_routes.py` | `/api/sandbox` endpoints — screener, sandbox account/holdings/trades, scheduler control. |
| `scheduler.py` | Automated daily pipeline — pre-market screener → AI analysis → sandbox execution → intraday monitoring → square-off at 15:15 IST. |
| `config.py` | Centralized `pydantic-settings` config — all env vars in one place. |
| `database.py` | MongoDB/Postgres client and `db` instance. |
| `dependencies.py` | FastAPI DI helpers — `get_repos`, `get_upstox`, `get_settings`. |
| `models.py` | Pydantic models: Stock, TradeRecommendation, Portfolio, TradeHistory, Settings, SandboxAccount, etc. |
| `stock_data.py` | Static `STOCK_UNIVERSE` list (125 stocks + 11 ETFs, 22 sectors). |
| `stock_init.py` | `initialize_stocks()` — clear and reload stock universe into DB. |

---

## API Overview

### Auth (`/api/auth/upstox`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/start-oauth` | Start automated OAuth2 flow — spins up redirect listener, returns login URL |
| `GET` | `/oauth-status` | Poll flow status: `idle \| pending \| complete \| error` |
| `POST` | `/exchange-code` | Manual fallback — exchange an auth code directly |
| `POST` | `/webhook` | V3 notifier webhook for production servers with a public HTTPS URL |

### Core (`/api`)

- **Root / health**: `GET /`, `GET /health`
- **Stocks**: `GET /stocks`, `GET /stocks/sector/{sector}`, `GET /stocks/sectors`, `POST /stocks/initialize`, `GET /stocks/{symbol}`, `POST /stocks/refresh`
- **Market**: `GET /market/status`
- **AI**: `POST /ai/analyze`, `GET /ai/analysis/latest`, `GET /ai/analysis/latest/{symbol}`, `GET /ai/analysis/history`, `POST /ai/generate-recommendation/{symbol}`, `POST /ai/scan-all`
- **Recommendations**: `GET /recommendations`, `GET /recommendations/pending`, `POST /recommendations/{id}/approve`
- **Portfolio**: `GET /portfolio`, `GET /portfolio/sector-breakdown`, `GET /funds`, `POST /portfolio/refresh-prices`, `POST /portfolio/scan-sells`, `POST /portfolio/{symbol}/sell`
- **Trades**: `GET /trades/history`, `GET /trades/stats`
- **Settings**: `GET /settings`, `POST /settings`, `GET /settings/models`, `POST /settings/model`, `GET /settings/upstox-status`
- **Dashboard**: `GET /dashboard/stats`
- **Debug**: `GET /debug/upstox-config`, `GET /debug/ai-config`, `GET /market/debug-quote/{symbol}`

### Agent (`/api/agent`)

- `POST /send` — Send user message, returns structured response blocks
- `GET /session` — Get or create today's session
- `GET /sessions` — List recent sessions
- `POST /session/new` — Start a new session
- `GET /status` — Agent status (model, mode, market)

### Sandbox (`/api/sandbox`)

- **Screener**: `POST /screener/run`, `GET /screener/latest`
- **Account**: `GET /account`, `POST /account/reset`
- **Holdings**: `GET /holdings`
- **Trades**: `GET /trades`
- **Strategy**: `GET /strategy`
- **Prices**: `POST /refresh-prices`, `POST /check-exits`
- **Scheduler**: `POST /scheduler/start`, `POST /scheduler/stop`, `GET /scheduler/config`, `POST /scheduler/config`, `POST /scheduler/scan-now`, `GET /scheduler/logs`

---

## Mode-Aware Filtering

All core data endpoints (portfolio, recommendations, trade history, trade stats, dashboard stats) are filtered by the current Upstox mode:

- **Sandbox mode** (`UPSTOX_USE_SANDBOX=true`): Only entries with `trade_mode: "sandbox"` are returned. Portfolio data from local database.
- **Live mode** (`UPSTOX_USE_SANDBOX=false`): Only entries with `trade_mode: "live"` are returned. Portfolio, holdings, and funds are fetched directly from Upstox APIs. Pre-trade fund validation checks available margin before placing orders.

New recommendations are tagged with the current mode at creation time. The same stock can exist independently in both sandbox and live portfolios.

Full request/response details: run the server and open http://localhost:8000/docs.
