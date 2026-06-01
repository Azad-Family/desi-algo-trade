"""AI/LLM layer — model management, Gemini client, response parsing."""
from ai.model_manager import (
    get_active_model,
    get_available_models,
    get_preferred_model,
    set_preferred_model,
    _model_mgr,
    _get_model_priority,
    MODEL_COOLDOWN_SECONDS,
)
from ai.gemini_client import _get_gemini_client, _call_gemini
