"""Portfolio business logic — Upstox sync, local portfolio CRUD, risk settings.

Extracted from routes.py:
  - _get_upstox_portfolio()
  - update_portfolio()
  - _get_risk_settings()
"""
import logging
from datetime import datetime, timezone
from models import Portfolio
from trading import SYMBOL_OVERRIDES

logger = logging.getLogger(__name__)


class PortfolioService:
    def __init__(self, repos, upstox_client=None):
        self.repos = repos
        self.upstox = upstox_client

    def current_trade_mode(self) -> str:
        return "sandbox" if (self.upstox and self.upstox.sandbox) else "live"

    async def get_risk_settings(self) -> tuple:
        """Load (max_trade_value, risk_per_trade_percent) from DB settings."""
        settings = await self.repos.settings.get()
        if settings:
            return (
                settings.get("max_trade_value", 100000.0),
                settings.get("risk_per_trade_percent", 2.0),
            )
        return 100000.0, 2.0

    async def get_upstox_portfolio(self) -> dict:
        """Fetch live portfolio from Upstox (holdings + positions) and normalize."""
        raw_holdings = await self.upstox.get_holdings()
        raw_positions = await self.upstox.get_positions()

        all_stocks = await self.repos.stocks.get_all_minimal()
        sector_map = {s["symbol"]: s.get("sector", "Unknown") for s in all_stocks}

        await self.upstox._ensure_instrument_map()
        isin_to_ts = {ik: ts for ts, ik in self.upstox._instrument_map.items()}
        ts_to_our: dict = {}
        for our_sym, isin_key in SYMBOL_OVERRIDES.items():
            actual_ts = isin_to_ts.get(isin_key, our_sym)
            ts_to_our[actual_ts] = our_sym
        for ts in self.upstox._instrument_map:
            if ts not in ts_to_our:
                ts_to_our[ts] = ts

        holdings = []
        for h in raw_holdings:
            qty = h.get("quantity", 0)
            if qty <= 0:
                continue
            upstox_sym = h.get("trading_symbol") or h.get("tradingsymbol", "")
            our_sym = ts_to_our.get(upstox_sym, upstox_sym)
            avg = float(h.get("average_price", 0))
            ltp = float(h.get("last_price", 0))
            invested = avg * qty
            current = ltp * qty
            holdings.append({
                "stock_symbol": our_sym,
                "stock_name": h.get("company_name", our_sym),
                "quantity": qty,
                "avg_buy_price": round(avg, 2),
                "current_price": round(ltp, 2),
                "invested_value": round(invested, 2),
                "current_value": round(current, 2),
                "pnl": round(float(h.get("pnl", current - invested)), 2),
                "pnl_percent": round((current - invested) / invested * 100, 2) if invested > 0 else 0,
                "day_change": h.get("day_change", 0),
                "day_change_percentage": h.get("day_change_percentage", 0),
                "sector": sector_map.get(our_sym, "Unknown"),
                "product_type": "CNC",
                "trade_mode": "live",
                "source": "upstox",
            })

        for p in raw_positions:
            qty = p.get("quantity", 0) or p.get("net_quantity", 0)
            if qty == 0:
                continue
            upstox_sym = p.get("trading_symbol") or p.get("tradingsymbol", "")
            our_sym = ts_to_our.get(upstox_sym, upstox_sym)
            buy_price = float(p.get("buy_price", 0) or p.get("average_price", 0))
            ltp = float(p.get("last_price", 0))
            invested = buy_price * abs(qty)
            current = ltp * abs(qty)
            holdings.append({
                "stock_symbol": our_sym,
                "stock_name": our_sym,
                "quantity": qty,
                "avg_buy_price": round(buy_price, 2),
                "current_price": round(ltp, 2),
                "invested_value": round(invested, 2),
                "current_value": round(current, 2),
                "pnl": round(float(p.get("pnl", current - invested)), 2),
                "pnl_percent": round((current - invested) / invested * 100, 2) if invested > 0 else 0,
                "sector": sector_map.get(our_sym, "Unknown"),
                "product_type": "INTRADAY" if p.get("product") == "I" else "CNC",
                "trade_mode": "live",
                "source": "upstox",
            })

        total_invested = sum(h["invested_value"] for h in holdings)
        total_current = sum(h["current_value"] for h in holdings)
        total_pnl = total_current - total_invested
        return {
            "holdings": holdings,
            "summary": {
                "total_invested": round(total_invested, 2),
                "total_current": round(total_current, 2),
                "total_pnl": round(total_pnl, 2),
                "total_pnl_percent": round(
                    (total_pnl / total_invested * 100) if total_invested > 0 else 0, 2
                ),
                "holdings_count": len(holdings),
            },
            "trade_mode": "live",
        }

    async def update_portfolio(
        self,
        symbol: str,
        name: str,
        action: str,
        quantity: int,
        price: float,
        sector: str,
        trade_mode: str = "simulated",
        trade_horizon: str = None,
        target_price: float = None,
        stop_loss: float = None,
        recommendation_id: str = None,
    ):
        """Update local portfolio DB after a trade executes."""
        existing = await self.repos.portfolio.get_one(symbol, trade_mode)

        if action == "BUY":
            if existing:
                new_qty = existing["quantity"] + quantity
                new_invested = existing["invested_value"] + (quantity * price)
                new_avg = new_invested / new_qty if new_qty > 0 else 0
                update_fields = {
                    "quantity": new_qty,
                    "avg_buy_price": new_avg,
                    "invested_value": new_invested,
                    "current_price": price,
                    "current_value": new_qty * price,
                    "trade_mode": trade_mode,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                if trade_horizon:
                    update_fields["trade_horizon"] = trade_horizon
                if target_price:
                    update_fields["target_price"] = target_price
                if stop_loss:
                    update_fields["stop_loss"] = stop_loss
                if recommendation_id:
                    update_fields["ai_recommendation_id"] = recommendation_id
                await self.repos.portfolio.update(symbol, trade_mode, update_fields)
            else:
                portfolio = Portfolio(
                    stock_symbol=symbol,
                    stock_name=name,
                    quantity=quantity,
                    avg_buy_price=price,
                    current_price=price,
                    invested_value=quantity * price,
                    current_value=quantity * price,
                    pnl=0.0,
                    pnl_percent=0.0,
                    sector=sector,
                    trade_mode=trade_mode,
                    trade_horizon=trade_horizon,
                    target_price=target_price,
                    stop_loss=stop_loss,
                    bought_at=datetime.now(timezone.utc).isoformat(),
                    ai_recommendation_id=recommendation_id,
                )
                await self.repos.portfolio.insert(portfolio.model_dump())

        elif action == "SELL" and existing:
            new_qty = existing["quantity"] - quantity
            if new_qty <= 0:
                await self.repos.portfolio.delete(symbol, trade_mode)
            else:
                new_invested = new_qty * existing["avg_buy_price"]
                await self.repos.portfolio.update(symbol, trade_mode, {
                    "quantity": new_qty,
                    "invested_value": new_invested,
                    "current_price": price,
                    "current_value": new_qty * price,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                })

    async def scan_cnc_exits(self, execute_exit_fn) -> int:
        """Check CNC sandbox holdings for exit signals (SELL CNC).

        Moved from scheduler.py._scan_cnc_exits(). Takes execute_exit_fn callable
        so there's no circular dependency on sandbox_service.
        """
        cnc_holdings = await self.repos.sandbox_holdings.get_by_product_type("CNC")
        if not cnc_holdings:
            return 0

        symbols = [h["stock_symbol"] for h in cnc_holdings]
        quotes = await self.upstox.get_batch_quotes(symbols)

        exits = 0
        for h in cnc_holdings:
            sym = h["stock_symbol"]
            price_data = quotes.get(sym)
            if not price_data:
                continue

            ltp = float(price_data.get("ltp", 0))
            if ltp <= 0:
                continue

            sl = h.get("stop_loss")
            tgt = h.get("target_price")
            exit_reason = None

            if h["action"] == "BUY":
                if sl and ltp <= sl:
                    exit_reason = "stop_loss_hit"
                elif tgt and ltp >= tgt:
                    exit_reason = "target_hit"

            if exit_reason:
                result = await execute_exit_fn(sym, ltp, exit_reason, product_type="CNC")
                if result["success"]:
                    exits += 1
                    logger.info(f"CNC exit: SELL {sym} @ Rs.{ltp} [{exit_reason}]")

        return exits
