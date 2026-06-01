"""Trade signal generation and validation.

Migration source: routes.py (recommend endpoint), scheduler.py (_classify_trade)
"""


def classify_trade(action: str, trade_horizon: str) -> tuple:
    """Classify a trade signal into (action, product_type).

    Returns:
        ("BUY", "CNC")        — bullish, swing/positional
        ("BUY", "INTRADAY")   — bullish, intraday
        ("SHORT", "INTRADAY") — bearish (always intraday in India)
    """
    if action == "SHORT":
        return "SHORT", "INTRADAY"

    if action == "BUY":
        if trade_horizon == "short_term":
            return "BUY", "INTRADAY"
        return "BUY", "CNC"

    return action, "CNC"


class SignalService:
    def __init__(self, repos, analysis_service):
        self.repos = repos
        self.analysis = analysis_service

    # TODO: migrate recommend() logic from routes.py
