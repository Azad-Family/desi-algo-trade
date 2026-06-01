# Frontend — Desi Algo Trade

React UI for the Desi Algo Trade AI Trading Agent. Built with React 19, React Router, Tailwind CSS, shadcn/ui, Framer Motion, and Recharts.

---

## Setup

```bash
cd frontend
yarn install
```

Set the backend URL (must match where the FastAPI server is running):

```bash
# Bash / zsh
export REACT_APP_BACKEND_URL=http://localhost:8000

# PowerShell
$env:REACT_APP_BACKEND_URL = "http://localhost:8000"
```

Start the development server:

```bash
yarn start
```

App runs at **http://localhost:3000**.

---

## Environment

| Variable | Default | Description |
|----------|---------|-------------|
| `REACT_APP_BACKEND_URL` | `http://localhost:8000` | Backend base URL — no `/api` suffix. |

---

## Pages

| Route | Page | Description |
|-------|------|-------------|
| `/` | **Agent** | Conversational AI agent — the primary interface for briefings, stock discovery, analysis, trade signals, and portfolio management through natural language. |
| `/research` | **Research** | Stock browser with live prices, sector filter, and AI analysis panel. Run individual analyses or scan all stocks. |
| `/trades` | **Trades** | Pending BUY/SHORT/SELL signals with approve/edit/reject actions, recommendation history, and executed trade log with stats. |
| `/portfolio` | **Portfolio** | Mode-scoped holdings with P&L, sector allocation pie chart, AI sell scan, and direct sell with quantity control. |
| `/sandbox` | **Sandbox** | Virtual paper trading dashboard — ₹1L virtual account, AI-driven strategy, automated scheduler control, and performance analytics. |
| `/settings` | **Settings** | Risk parameters, Gemini model selector, Upstox connectivity status, and the OAuth2 token flow. |

---

## Upstox OAuth2 Token Flow (Settings Page)

The Settings page includes a one-click flow to obtain and renew the Upstox access token without any copy-pasting.

**How to use:**

1. Set `UPSTOX_CLIENT_ID`, `UPSTOX_CLIENT_SECRET`, and `UPSTOX_REDIRECT_URI` in `backend/.env`.
2. Register the same redirect URL in the [Upstox Developer Portal](https://developer.upstox.com) under your app settings.
3. Open the Settings page → **Upstox Connection** → click **"Login with Upstox"**.
4. A browser tab opens with the Upstox login page — log in and approve.
5. Upstox redirects to your configured URL (e.g. `http://127.0.0.1:8222/redirect?code=...`). The backend captures the code automatically.
6. The browser tab shows **"Login successful! You can close this tab."**
7. The Settings page detects completion and refreshes the token status — no restart needed.

The token is persisted in the database and restored automatically on each server restart.

---

## Key Dependencies

| Package | Purpose |
|---------|---------|
| `react` / `react-dom` | UI framework |
| `react-router-dom` | Client-side routing |
| `axios` | HTTP client for all API calls |
| `tailwindcss` | Utility-first CSS |
| `framer-motion` | Animations and transitions |
| `recharts` | Charts (sector allocation pie, P&L graphs) |
| `lucide-react` | Icon library |
| `sonner` | Toast notifications |
| `@radix-ui/*` | Accessible headless UI primitives (via shadcn/ui) |

---

## Project Structure

```
src/
├── pages/
│   ├── AgentChat.jsx      # Conversational AI agent
│   ├── AIResearch.jsx     # Stock browser + analysis
│   ├── TradeQueue.jsx     # Recommendations + trade log
│   ├── Portfolio.jsx      # Holdings + P&L
│   ├── Sandbox.jsx        # Paper trading dashboard
│   └── Settings.jsx       # Risk settings, model selector, Upstox token flow
├── components/
│   └── ui/                # shadcn/ui components (Button, Card, Input, etc.)
├── hooks/
│   └── use-toast.js
└── lib/
    └── utils.js
```

See [root README](../README.md) for full project overview and architecture.
