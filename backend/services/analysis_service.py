"""AI analysis orchestration — coordinates indicator computation and LLM calls.

Migration source: ai_engine.py, routes.py (analyze endpoint logic)
"""


class AnalysisService:
    def __init__(self, repos, market_data_service, ai_model_manager):
        self.repos = repos
        self.market_data = market_data_service
        self.model_manager = ai_model_manager

    # TODO: migrate analyze() orchestration from routes.py + ai_engine.py
