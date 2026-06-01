"""Upstox OAuth2 authorization-code flow — fully automated.

Flow:
  1. POST /api/auth/upstox/start-oauth   — starts a local listener on the redirect port,
                                            returns the Upstox login URL
  2. User opens the login URL in their browser and approves
  3. Upstox redirects to http://127.0.0.1:<port>/redirect?code=XXX
  4. Our local listener captures the code, exchanges it for a token automatically,
     shows a "Login successful" page, and closes
  5. GET  /api/auth/upstox/oauth-status  — frontend polls this until complete
  POST /api/auth/upstox/exchange-code    — manual fallback (paste code yourself)
  POST /api/auth/upstox/webhook         — V3 notifier webhook (production use)
"""
import asyncio
import logging
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse, parse_qs
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from config import settings as app_settings
from dependencies import get_repos, get_upstox

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth/upstox", tags=["auth"])

UPSTOX_AUTH_DIALOG = "https://api.upstox.com/v2/login/authorization/dialog"
UPSTOX_TOKEN_URL   = "https://api.upstox.com/v2/login/authorization/token"

# ── In-process OAuth state ─────────────────────────────────────────────────────
_oauth_status: str = "idle"          # idle | pending | complete | error
_oauth_error:  Optional[str] = None
_oauth_user:   dict = {}
_redirect_server: Optional[asyncio.Server] = None


def _reset_state(status: str, error: Optional[str] = None, user: Optional[dict] = None):
    global _oauth_status, _oauth_error, _oauth_user
    _oauth_status = status
    _oauth_error  = error
    _oauth_user   = user or {}


def _require_oauth_config():
    if not app_settings.upstox_client_id or not app_settings.upstox_client_secret:
        raise HTTPException(
            status_code=400,
            detail="UPSTOX_CLIENT_ID and UPSTOX_CLIENT_SECRET must be set in backend/.env",
        )


# ── Redirect-port listener ─────────────────────────────────────────────────────

async def _exchange_code_internal(code: str, repos, upstox) -> dict:
    """Exchange an auth code for a token and persist it."""
    form_data = {
        "code": code,
        "client_id": app_settings.upstox_client_id,
        "client_secret": app_settings.upstox_client_secret,
        "redirect_uri": app_settings.upstox_redirect_uri,
        "grant_type": "authorization_code",
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            UPSTOX_TOKEN_URL,
            data=form_data,
            headers={"Accept": "application/json"},
        )

    if resp.status_code != 200:
        raise RuntimeError(f"Upstox token exchange failed ({resp.status_code}): {resp.text}")

    data = resp.json()
    access_token = data.get("access_token")
    if not access_token:
        raise RuntimeError("No access_token in Upstox response")

    if upstox:
        upstox.set_live_token(access_token)

    await repos.settings.upsert({
        "upstox_live_token": access_token,
        "upstox_token_user_id": data.get("user_id"),
        "upstox_token_user_name": data.get("user_name"),
        "upstox_token_updated_at": datetime.now(timezone.utc).isoformat(),
    })

    logger.info("Upstox token obtained. user_id=%s", data.get("user_id"))
    return {"user_id": data.get("user_id"), "user_name": data.get("user_name")}


def _make_handler(repos, upstox):
    """Return an asyncio stream handler that captures the OAuth redirect."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        global _redirect_server

        try:
            raw = await asyncio.wait_for(reader.read(8192), timeout=30)
            request_line = raw.decode("utf-8", errors="replace").split("\r\n")[0]
            # e.g. "GET /redirect?code=cyFIEY HTTP/1.1"
            parts = request_line.split(" ")
            path  = parts[1] if len(parts) >= 2 else "/"

            qs    = parse_qs(urlparse(path).query)
            code  = qs.get("code",  [None])[0]
            error = qs.get("error", [None])[0]

            if code:
                try:
                    user = await _exchange_code_internal(code, repos, upstox)
                    _reset_state("complete", user=user)
                    html = (
                        "<html><body style='font-family:sans-serif;text-align:center;padding:60px'>"
                        "<h2 style='color:#22c55e'>Login successful!</h2>"
                        "<p>Your Upstox access token has been applied. You can close this tab.</p>"
                        "</body></html>"
                    )
                except Exception as exc:
                    _reset_state("error", error=str(exc))
                    html = (
                        f"<html><body style='font-family:sans-serif;text-align:center;padding:60px'>"
                        f"<h2 style='color:#ef4444'>Login failed</h2><p>{exc}</p>"
                        f"</body></html>"
                    )
            else:
                msg = error or "no code returned"
                _reset_state("error", error=f"Upstox returned: {msg}")
                html = (
                    f"<html><body style='font-family:sans-serif;text-align:center;padding:60px'>"
                    f"<h2 style='color:#ef4444'>Login failed</h2><p>{msg}</p>"
                    f"</body></html>"
                )

            response = (
                f"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n"
                f"Content-Length: {len(html)}\r\nConnection: close\r\n\r\n{html}"
            )
            writer.write(response.encode())
            await writer.drain()

        except Exception as exc:
            _reset_state("error", error=str(exc))
            logger.error("Redirect handler error: %s", exc)
        finally:
            try:
                writer.close()
            except Exception:
                pass
            # Shut down the listener now that we have the code
            if _redirect_server:
                _redirect_server.close()
                _redirect_server = None

    return handle


async def _start_redirect_listener(repos, upstox):
    global _redirect_server

    # Stop any previous listener
    if _redirect_server:
        _redirect_server.close()
        _redirect_server = None

    parsed = urlparse(app_settings.upstox_redirect_uri)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8222

    _redirect_server = await asyncio.start_server(
        _make_handler(repos, upstox), host=host, port=port
    )
    logger.info("OAuth redirect listener started on %s:%s", host, port)


# ── Endpoints ──────────────────────────────────────────────────────────────────

@router.post("/start-oauth")
async def start_oauth(repos=Depends(get_repos), upstox=Depends(get_upstox)):
    """Start the automated OAuth2 flow.

    Spins up a local listener on the redirect port, then returns the Upstox
    login URL.  The frontend opens it in a new tab; after the user approves,
    Upstox redirects back, the listener captures the code automatically,
    and the token is applied with no copy-paste needed.
    """
    _require_oauth_config()
    _reset_state("pending")

    try:
        await _start_redirect_listener(repos, upstox)
    except OSError as exc:
        _reset_state("error", error=str(exc))
        raise HTTPException(
            status_code=500,
            detail=f"Could not start redirect listener: {exc}",
        )

    params = {
        "response_type": "code",
        "client_id":     app_settings.upstox_client_id,
        "redirect_uri":  app_settings.upstox_redirect_uri,
    }
    login_url = f"{UPSTOX_AUTH_DIALOG}?{urlencode(params)}"
    return {"login_url": login_url, "status": "pending"}


@router.get("/oauth-status")
async def get_oauth_status():
    """Poll this endpoint after opening the login URL.

    Returns one of: idle | pending | complete | error
    """
    return {
        "status":    _oauth_status,
        "error":     _oauth_error,
        "user_id":   _oauth_user.get("user_id"),
        "user_name": _oauth_user.get("user_name"),
    }


@router.post("/exchange-code")
async def exchange_code(body: dict, repos=Depends(get_repos), upstox=Depends(get_upstox)):
    """Manual fallback: paste the code from the redirect URL and exchange it."""
    _require_oauth_config()

    code = (body.get("code") or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="Missing 'code' in request body")

    try:
        user = await _exchange_code_internal(code, repos, upstox)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    return {"status": "ok", "message": "Access token applied", **user}


@router.post("/webhook")
async def upstox_token_webhook(request: Request, repos=Depends(get_repos), upstox=Depends(get_upstox)):
    """V3 notifier webhook — for production servers with a public HTTPS URL."""
    body = await request.json()
    logger.info("Upstox webhook received: message_type=%s", body.get("message_type"))

    if body.get("message_type") != "access_token":
        return {"status": "ignored", "message_type": body.get("message_type")}

    access_token = body.get("access_token")
    if not access_token:
        raise HTTPException(status_code=400, detail="No access_token in webhook payload")

    if upstox:
        upstox.set_live_token(access_token)

    await repos.settings.upsert({
        "upstox_live_token":       access_token,
        "upstox_token_issued_at":  body.get("issued_at"),
        "upstox_token_expires_at": body.get("expires_at"),
        "upstox_token_updated_at": datetime.now(timezone.utc).isoformat(),
    })

    logger.info("Upstox token stored via webhook. expires_at=%s", body.get("expires_at"))
    return {"status": "ok", "message": "Access token received and applied"}
