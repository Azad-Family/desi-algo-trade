"""Backward-compatibility re-export — logic lives in analysis/ package."""
from analysis.indicators import (
    candles_to_dataframe,
    compute_indicators,
    format_indicators_for_prompt,
    format_technical_numbers_for_ai,
)
from analysis.scorecard import SIGNAL_WEIGHTS, compute_signal_scorecard
from analysis.constraints import compute_trade_constraints

__all__ = [
    "candles_to_dataframe",
    "compute_indicators",
    "format_indicators_for_prompt",
    "format_technical_numbers_for_ai",
    "SIGNAL_WEIGHTS",
    "compute_signal_scorecard",
    "compute_trade_constraints",
]
