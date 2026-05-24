# AI Trading Agent — Tool Reference

Backend: FastAPI at `http://localhost:8000`
All endpoints prefixed with `/api` unless noted.

## Trading Mode

The system runs in **sandbox** (paper trading) or **live** mode.
All portfolio, recommendation, and trade endpoints are mode-aware — they return data for the active mode only.
Check mode: `GET /api/settings/upstox-status` → `sandbox` field.

---

## Market Data

### GET /api/market/context
Market pulse: Nifty 50, Bank Nifty, India VIX levels + day change, market regime (bull/bear/sideways), advance/decline ratio, sector performance rankings, FII/DII activity.
Call this first to understand the macro environment.

### GET /api/stocks/quote/{symbols}
Live price quotes. Pass comma-separated symbols.
Example: `GET /api/stocks/quote/TCS,INFY,RELIANCE`
Returns: ltp, change_percent, volume, OHLC for each stock.

### GET /api/stocks
All stocks in the universe with symbol, name, sector, current_price, change_percent.

### GET /api/stocks/{symbol}
Single stock details from the database (not live — use `/quote` for live prices).

### GET /api/stocks/sector/{sector}
Filter stocks by sector name.

### GET /api/stocks/sectors
All sectors with stock counts.

### GET /api/market/status
Whether NSE market is currently open or closed.

---

## Technical Analysis

### GET /api/stocks/{symbol}/technical
Full technical indicators computed from historical candles:
- RSI (14), MACD histogram, Stochastic RSI
- EMA 9/20/50/200 crossovers
- Bollinger Bands, Supertrend signal
- Pivot points (classic), support/resistance levels
- Volume analysis, OBV
- Composite signal scorecard (-100 to +100)
- `technical_summary`: formatted text block with all indicators

Always call this before making any trade assessment.

### GET /api/stocks/{symbol}/candles
Historical OHLCV daily candle data. Query param: `days` (default 90).
Returns: array of `{date, open, high, low, close, volume}` objects.
Useful for charting or custom indicator computation.

### GET /api/market/correlation/{symbol}
Correlated peers for a stock: top 5 most correlated stocks with coefficients, plus beta vs Nifty 50. Useful for sector dynamics and pair trade ideas.

### POST /api/market/compute-correlations
Trigger fresh correlation matrix computation across the stock universe (daily job).

---

## Fundamental Data

### GET /api/stocks/{symbol}/fundamentals
PE ratio, market cap, 52-week range, upcoming earnings dates, recent corporate actions (dividends, splits, bonuses). Returns both raw data and a formatted summary.

---

## Stock Screening

### POST /api/sandbox/screener/run
Run the technical screener across all stocks. Query param: `min_score` (default 25.0).
Returns ranked `buy_candidates` and `short_candidates` with composite scores, RSI, supertrend signal.

### GET /api/sandbox/screener/latest
Most recent screener results (cached from last run).

---

## AI Analysis

### POST /api/ai/analyze
Portfolio-aware AI analysis. Body: `{"stock_symbol": "TCS", "analysis_type": "hybrid"}`.
- Stock NOT in portfolio → ENTRY mode (may produce BUY signal)
- Stock IN portfolio → EXIT mode (may produce SELL signal)
Returns: analysis text, confidence score, key signals, trade horizon. Auto-generates a trade recommendation if actionable.

### POST /api/ai/deep-research/{symbol}
3-step deep research: ANALYZE → VERIFY → SIGNAL.
Most thorough analysis — uses market context, fundamentals, correlation, multi-step reasoning with confidence gating. Query param: `analysis_type` (default "hybrid").

### POST /api/ai/generate-recommendation/{symbol}
Generate a validated trade recommendation with entry price, target, stop-loss, and quantity calculated from risk settings. Creates a pending recommendation.

### POST /api/ai/scan-all
Scan entire stock universe: technical screening → AI analysis on top candidates → generates pending recommendations.

### GET /api/ai/analysis/latest/{symbol}
Most recent AI analysis for a specific stock.

### GET /api/ai/analysis/history
Recent analyses across all stocks. Query params: `limit` (default 20), `date` (YYYY-MM-DD, filters to that day).
Example: `GET /api/ai/analysis/history?date=2026-03-31` — today's analyses only.

---

## Trade Recommendations

### GET /api/recommendations/pending
Pending trade recommendations awaiting approval. Optional query: `action=BUY|SELL|SHORT`.

### GET /api/recommendations
All recommendations for the current mode. Query params: `status`, `action`.

### POST /api/recommendations/{rec_id}/approve
Approve or reject a recommendation. Body: `{"approved": true}` or `{"approved": false}`.
If approved, places the order (real or simulated) and updates portfolio.

---

## Portfolio

### GET /api/portfolio
Current holdings with quantities, buy prices, current values, P&L, and summary totals.

### GET /api/portfolio/sector-breakdown
Portfolio breakdown by sector.

### POST /api/portfolio/refresh-prices
Update current prices for all portfolio holdings from Upstox.

### POST /api/portfolio/scan-sells
Scan all holdings for AI sell signals. Generates SELL recommendations for positions that should be exited.

### POST /api/portfolio/{symbol}/sell
Directly sell a holding (full or partial). Query param: `quantity` (optional, defaults to full position).

### GET /api/funds
Available funds/margin from Upstox.

---

## Trade History & Stats

### GET /api/trades/history
Trade execution history. Query param: `limit` (default 50).

### GET /api/trades/stats
Trading statistics: total trades, win rate, average P&L, best/worst trade, Sharpe ratio.

---

## Sandbox (Paper Trading)

### GET /api/sandbox/account
Sandbox account overview: starting capital, current value, total P&L, stats.

### GET /api/sandbox/holdings
Current sandbox holdings.

### POST /api/sandbox/holdings/{symbol}/exit
Manually exit a sandbox position at current market price.

### POST /api/sandbox/reset
Reset sandbox to starting state (Rs.1,00,000).

---

## Scheduler (Automated Trading)

### GET /api/sandbox/scheduler/status
Scheduler status: running, config, next run time.

### POST /api/sandbox/scheduler/start
Start the automated daily scanner.

### POST /api/sandbox/scheduler/stop
Stop the scheduler.

### POST /api/sandbox/scheduler/run-now
Trigger a full daily scan immediately.

### GET /api/sandbox/scheduler/logs
Recent scheduler run logs. Query param: `limit` (default 20).

---

## Settings

### GET /api/settings
Risk management and trading parameters: max_trade_value, risk_per_trade_percent, etc.

### POST /api/settings
Update risk parameters. Body: settings object.

### GET /api/settings/upstox-status
Upstox connection status, trade mode (sandbox/live), token status.

### GET /api/settings/models
Available Gemini models and which one is currently preferred.

### POST /api/settings/model
Set preferred Gemini model. Body: `{"model": "gemini-2.5-flash"}` or `{"model": null}` for auto.

---

## Pairs Trading

### POST /api/pairs/identify
Identify tradeable pairs from correlation data.

### GET /api/pairs
All stable pairs currently tracked.

### POST /api/pairs/scan-signals
Scan pairs for entry/exit signals based on z-scores.

### GET /api/pairs/trades
Open pair trades for the current mode.

---

## Agent Chat (In-App AI Agent)

### POST /api/agent/message
Send a message to the in-app agent. Body:
```json
{
  "message": "Analyze TCS",
  "session_id": "optional-session-id",
  "tools": ["get_technical_analysis", "get_fundamentals", "search_web"]
}
```
The `tools` field controls which capabilities the agent can use. Pass `[]` or omit for a cheap chat-only response (no function calling). Use tool presets or pick individual tools for targeted queries.

### GET /api/agent/tools
Returns all available tools with descriptions and preset configurations:
```json
{
  "tools": [{"name": "get_market_overview", "description": "..."}],
  "presets": {
    "quick_chat": [],
    "market_scan": ["get_market_overview", "get_stock_quote", ...],
    "analyze": [...],
    "deep_analyze": [...],
    "trade": [...],
    "portfolio": [...],
    "all": [...]
  }
}
```

### GET /api/agent/session/current
Today's active session with full message history.

### POST /api/agent/session/new
Force-start a fresh session.

### GET /api/agent/sessions
List past sessions (most recent first). Query param: `limit` (default 30).

### GET /api/agent/status
Live status: messages today, focus, analyzed stocks, pending trades.

---

## Typical Workflows

**Quick market check:**
1. `GET /api/market/context` — macro view
2. `GET /api/stocks/quote/NIFTY50,BANKNIFTY` — index prices

**Analyze a stock:**
1. `GET /api/stocks/{symbol}/technical` — technical setup
2. `GET /api/stocks/{symbol}/fundamentals` — fundamental data
3. `GET /api/market/correlation/{symbol}` — peer behavior
4. Use the data above to form your own view, OR:
5. `POST /api/ai/analyze` — let AI do the full analysis

**Find trading opportunities:**
1. `POST /api/sandbox/screener/run` — scan for setups
2. Pick top candidates from results
3. `GET /api/stocks/{symbol}/technical` on each
4. `POST /api/ai/generate-recommendation/{symbol}` for trade signals

**Manage trades:**
1. `GET /api/recommendations/pending` — see what's pending
2. `POST /api/recommendations/{rec_id}/approve` with `{"approved": true}`
3. `GET /api/portfolio` — check positions
4. `POST /api/portfolio/scan-sells` — check for exits
