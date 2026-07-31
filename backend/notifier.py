"""Notification transport — currently Telegram.

Reads credentials from the environment:
  TELEGRAM_BOT_TOKEN  — bot token from @BotFather
  TELEGRAM_CHAT_ID    — chat/channel id to deliver messages to

If either is missing, sending is a graceful no-op so the rest of the
system keeps working without notifications configured.
"""

import logging
import os

import httpx

logger = logging.getLogger(__name__)


def is_telegram_configured() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


async def send_telegram(text: str) -> bool:
    """Send a Markdown message to the configured Telegram chat.

    Returns True if delivered, False otherwise (never raises).
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        logger.debug("Telegram not configured — skipping notification")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                return True
            logger.warning(
                f"Telegram send failed ({resp.status_code}): {resp.text[:200]}"
            )
            return False
    except Exception as e:
        logger.warning(f"Telegram send error: {e}")
        return False
