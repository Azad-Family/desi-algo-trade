"""Timing-alert engine (alert-only).

Watches reviewed theses against live prices and raises actionable alerts
when a moment arrives — entry zone reached, stop-loss/target hit, or thesis
invalidated. Alerts NEVER place orders; they only tell the trader WHEN to
review and act.

Delivery: persisted to db.alerts + optional Telegram push.
"""

import logging
from datetime import datetime, timezone

from database import db
from trading import UpstoxClient
from models import TradeAlert
from notifier import send_telegram

logger = logging.getLogger(__name__)

_upstox = UpstoxClient()

_ALERT_EMOJI = {
    "entry_ready": "\U0001F3AF",   # 🎯
    "exit_target": "\U0001F4B0",   # 💰
    "exit_stop": "\U0001F6D1",     # 🛑
    "thesis_broken": "\u26A0\uFE0F",  # ⚠️
}


def _current_mode() -> str:
    return "sandbox" if _upstox.sandbox else "live"


async def _monitor_settings() -> dict:
    s = await db.settings.find_one({"id": "main_settings"}, {"_id": 0}) or {}
    return {
        "live_monitor_enabled": s.get("live_monitor_enabled", True),
        "telegram_alerts_enabled": s.get("telegram_alerts_enabled", True),
    }


async def raise_alert(
    alert_type: str,
    symbol: str,
    title: str,
    message: str,
    *,
    stock_name: str = "",
    reasoning: str = "",
    price: float = None,
    level: float = None,
    rec_id: str = None,
    position_id: str = None,
    trade_mode: str = None,
    send_tg: bool = True,
) -> bool:
    """Create an alert if not already raised today. Returns True if created."""
    mode = trade_mode or _current_mode()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    dedup_key = f"{today}:{mode}:{symbol}:{alert_type}"

    existing = await db.alerts.find_one(
        {"dedup_key": dedup_key, "status": {"$ne": "dismissed"}}, {"_id": 1}
    )
    if existing:
        return False

    alert = TradeAlert(
        alert_type=alert_type,
        stock_symbol=symbol,
        stock_name=stock_name or symbol,
        trade_mode=mode,
        title=title,
        message=message,
        reasoning=reasoning,
        price=price,
        level=level,
        rec_id=rec_id,
        position_id=position_id,
        dedup_key=dedup_key,
    )

    delivered = False
    if send_tg:
        emoji = _ALERT_EMOJI.get(alert_type, "\U0001F514")
        tg_text = (
            f"{emoji} *{title}*\n"
            f"`{symbol}` · {mode.upper()}\n\n"
            f"{message}"
        )
        if reasoning:
            tg_text += f"\n\n_{reasoning}_"
        delivered = await send_telegram(tg_text)

    alert.delivered_telegram = delivered
    await db.alerts.insert_one(alert.model_dump())
    logger.info(f"[ALERT] {alert_type} {symbol} ({mode}) — telegram={delivered}")
    return True


async def check_exit_alerts() -> int:
    """Scan open positions for stop-loss / target / invalidation hits.

    Works for both LONG (BUY) and SHORT positions. Alert-only — never sells.
    """
    settings = await _monitor_settings()
    if not settings["live_monitor_enabled"]:
        return 0

    send_tg = settings["telegram_alerts_enabled"]
    mode = _current_mode()
    holdings = await db.portfolio.find({"trade_mode": mode}, {"_id": 0}).to_list(200)
    if not holdings:
        return 0

    symbols = [h["stock_symbol"] for h in holdings]
    quotes = await _upstox.get_batch_quotes(symbols)

    raised = 0
    for h in holdings:
        sym = h["stock_symbol"]
        q = quotes.get(sym, {})
        ltp = float(q.get("ltp", 0)) if q else 0
        if ltp <= 0:
            continue

        is_short = h.get("is_short", False) or h.get("action") == "SHORT"
        target = h.get("target_price")
        stop = h.get("stop_loss")
        name = h.get("stock_name", sym)
        pos_id = h.get("id")

        if not is_short:
            # LONG: stop below, target above
            if stop and ltp <= stop:
                if await raise_alert(
                    "exit_stop", sym,
                    "Stop-loss hit — review exit",
                    f"{name} at Rs.{ltp:.2f} has hit your stop-loss (Rs.{stop:.2f}). "
                    f"Consider exiting to protect capital.",
                    stock_name=name, price=ltp, level=stop,
                    position_id=pos_id, trade_mode=mode, send_tg=send_tg,
                ):
                    raised += 1
            elif target and ltp >= target:
                if await raise_alert(
                    "exit_target", sym,
                    "Target hit — book profit?",
                    f"{name} at Rs.{ltp:.2f} reached your target (Rs.{target:.2f}). "
                    f"Consider booking profit or trailing your stop.",
                    stock_name=name, price=ltp, level=target,
                    position_id=pos_id, trade_mode=mode, send_tg=send_tg,
                ):
                    raised += 1
        else:
            # SHORT: stop above, target below
            if stop and ltp >= stop:
                if await raise_alert(
                    "exit_stop", sym,
                    "Short stop-loss hit — review cover",
                    f"{name} at Rs.{ltp:.2f} has risen to your stop (Rs.{stop:.2f}). "
                    f"Consider covering the short to limit loss.",
                    stock_name=name, price=ltp, level=stop,
                    position_id=pos_id, trade_mode=mode, send_tg=send_tg,
                ):
                    raised += 1
            elif target and ltp <= target:
                if await raise_alert(
                    "exit_target", sym,
                    "Short target hit — cover?",
                    f"{name} at Rs.{ltp:.2f} dropped to your target (Rs.{target:.2f}). "
                    f"Consider covering to book profit.",
                    stock_name=name, price=ltp, level=target,
                    position_id=pos_id, trade_mode=mode, send_tg=send_tg,
                ):
                    raised += 1

    return raised


async def check_entry_alerts() -> int:
    """Scan pending recommendations for price entering their entry zone.

    Raises an 'entry_ready' alert once per rec, when LTP is inside
    [entry_zone_low, entry_zone_high]. Marks the rec so it won't repeat.
    """
    settings = await _monitor_settings()
    if not settings["live_monitor_enabled"]:
        return 0

    send_tg = settings["telegram_alerts_enabled"]
    mode = _current_mode()
    recs = await db.trade_recommendations.find(
        {
            "status": "pending",
            "trade_mode": mode,
            "entry_alerted": {"$ne": True},
            "entry_zone_low": {"$ne": None},
            "entry_zone_high": {"$ne": None},
        },
        {"_id": 0},
    ).to_list(100)
    if not recs:
        return 0

    symbols = [r["stock_symbol"] for r in recs]
    quotes = await _upstox.get_batch_quotes(symbols)

    raised = 0
    for r in recs:
        sym = r["stock_symbol"]
        q = quotes.get(sym, {})
        ltp = float(q.get("ltp", 0)) if q else 0
        low = r.get("entry_zone_low")
        high = r.get("entry_zone_high")
        if ltp <= 0 or low is None or high is None:
            continue

        if low <= ltp <= high:
            name = r.get("stock_name", sym)
            action = r.get("action", "BUY")
            target = r.get("target_price")
            stop = r.get("stop_loss")
            created = await raise_alert(
                "entry_ready", sym,
                f"Entry zone reached — {action}",
                f"{name} at Rs.{ltp:.2f} is inside the entry zone "
                f"(Rs.{low:.2f}-Rs.{high:.2f}). Target Rs.{target:.2f}"
                + (f", SL Rs.{stop:.2f}" if stop else "")
                + ". Review the memo and approve if the thesis still holds.",
                stock_name=name, reasoning=(r.get("ai_reasoning", "") or "")[:280],
                price=ltp, level=low, rec_id=r.get("id"),
                trade_mode=mode, send_tg=send_tg,
            )
            if created:
                await db.trade_recommendations.update_one(
                    {"id": r["id"]}, {"$set": {"entry_alerted": True}}
                )
                raised += 1

    return raised
