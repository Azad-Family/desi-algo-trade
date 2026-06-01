"""Gemini API wrapper — client creation and raw API calls."""
import logging

from ai.model_manager import _model_mgr, _get_model_priority

logger = logging.getLogger(__name__)


def _is_retryable_error(exc: Exception) -> bool:
    """Detect errors that should trigger model fallback."""
    msg = str(exc).lower()
    if "429" in msg or "resource_exhausted" in msg:
        return True
    if "rate" in msg and "limit" in msg:
        return True
    if "quota" in msg:
        return True
    if "404" in msg or "not_found" in msg or "not found" in msg:
        return True
    if "503" in msg or "unavailable" in msg:
        return True
    return False


def _get_gemini_client():
    """Get configured Gemini client using the google.genai SDK."""
    from google import genai
    from config import settings
    api_key = settings.google_gemini_key
    if not api_key:
        return None
    return genai.Client(api_key=api_key)


def _call_gemini(client, prompt: str, config, max_retries: int = 4):
    """Call Gemini with automatic model fallback on rate-limit errors."""
    errors = []
    tried = set()

    for attempt in range(max_retries + 1):
        model = _model_mgr.get_model()
        if model in tried:
            remaining = [m for m in _get_model_priority() if m not in tried]
            if not remaining:
                break
            model = remaining[0]

        tried.add(model)
        try:
            logger.info(f"Gemini call → model={model} (attempt {attempt + 1})")
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
            return response
        except Exception as e:
            if _is_retryable_error(e):
                _model_mgr.mark_rate_limited(model)
                errors.append((model, e))
                continue
            raise

    models_tried = ", ".join(m for m, _ in errors)
    raise RuntimeError(
        f"All Gemini models rate-limited ({models_tried}). Last error: {errors[-1][1]}"
    )
