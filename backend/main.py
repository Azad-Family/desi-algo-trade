"""Entry point — will replace server.py after Phase 2 route split is complete.

During migration, this re-exports the app from server.py so uvicorn can use
either `server:app` or `main:app` interchangeably.
"""
from server import app  # noqa: F401 — re-exported for `uvicorn main:app`

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info",
    )
