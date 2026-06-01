"""Model selection, priority, fallback, and cooldown management."""
import logging
import time
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_MODEL_PRIORITY = [
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.1-flash-lite-preview",
]
MODEL_COOLDOWN_SECONDS = 60


def _get_model_priority() -> List[str]:
    from config import settings
    raw = settings.gemini_model_priority
    if raw.strip():
        return [m.strip() for m in raw.split(",") if m.strip()]
    return list(DEFAULT_MODEL_PRIORITY)


class _ModelManager:
    """Tracks rate-limited models and picks the best available one.

    Supports a user-preferred model override. When set, the preferred model
    is tried first; on rate-limit it falls back through the priority list.
    """

    def __init__(self):
        self._cooldowns: Dict[str, float] = {}
        self._preferred: Optional[str] = None

    def set_preferred(self, model: Optional[str]):
        self._preferred = model
        logger.info(f"Preferred model set to: {model or '(auto)'}")

    @property
    def preferred(self) -> Optional[str]:
        return self._preferred

    def mark_rate_limited(self, model: str):
        self._cooldowns[model] = time.time()
        logger.warning(f"Model {model} rate-limited — cooling down for {MODEL_COOLDOWN_SECONDS}s")

    def _ordered_models(self) -> List[str]:
        base = _get_model_priority()
        if self._preferred and self._preferred in base:
            return [self._preferred] + [m for m in base if m != self._preferred]
        if self._preferred:
            return [self._preferred] + base
        return base

    def get_model(self) -> str:
        now = time.time()
        for model in self._ordered_models():
            limited_at = self._cooldowns.get(model)
            if limited_at is None or (now - limited_at) > MODEL_COOLDOWN_SECONDS:
                self._cooldowns.pop(model, None)
                return model
        fallback = self._ordered_models()[0]
        logger.warning(f"All models on cooldown, falling back to {fallback}")
        return fallback

    def current_model(self) -> str:
        return self.get_model()


_model_mgr = _ModelManager()


def get_active_model() -> str:
    """Public accessor for the currently active model name."""
    return _model_mgr.current_model()


def get_available_models() -> List[str]:
    """Return the full ordered list of models from env config."""
    return _get_model_priority()


def get_preferred_model() -> Optional[str]:
    """Return the user-selected preferred model, or None for auto."""
    return _model_mgr.preferred


def set_preferred_model(model: Optional[str]):
    """Set the user-preferred model (None = auto/default priority)."""
    _model_mgr.set_preferred(model)
