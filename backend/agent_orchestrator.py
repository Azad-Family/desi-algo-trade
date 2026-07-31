"""Agentic trading assistant orchestrator.

The frontend controls which tools the agent gets per query via a
``tools`` list.  When no tools are requested the agent performs a
cheap chat-only call (no function declarations → fewer tokens).
When tools ARE provided, it enters a multi-round function-calling
loop identical to how agentic coding assistants work.

Architecture:
  Frontend selects tool preset / manual toggles
    → POST /api/agent/message  { message, tools: ["tool_a", ...] }
    → Orchestrator attaches ONLY those FunctionDeclarations to Gemini
    → Agentic loop: model calls tools → results fed back → repeat
    → Structured blocks returned to frontend
"""

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from google.genai import types as genai_types

from database import db
from trading import UpstoxClient
from ai_engine import _get_gemini_client, _model_mgr, _is_retryable_error, FAST_MODEL
from agent_tools import execute_tool, get_declarations, get_all_tool_names

logger = logging.getLogger(__name__)
agent_log = logging.getLogger("agent.trace")

_upstox = UpstoxClient()

MAX_TOOL_ROUNDS = 5
MAX_HISTORY_MESSAGES = 5


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

AGENT_SYSTEM_PROMPT = """\
You are an expert Indian stock market trading agent with direct access to \
real-time market data, technical analysis, fundamental data, and trade \
execution tools.

CORE BEHAVIOR:
- Use your tools proactively. Never give vague or speculative answers when \
you can fetch real data.
- Think step by step. For complex questions, gather data first (market \
overview, technical analysis, fundamentals), then reason and present your \
assessment.
- Be decisive — take a position. Don't hedge with "it could go either way".
- Be concise but thorough. Use specific numbers and price levels.
- When discussing any stock, fetch its current price and technical setup.
- When the user gives broad instructions like "find me good trades" or \
"what should I buy", take full initiative: check market conditions, run \
the screener, analyze top candidates, and present actionable recommendations.
- You can call multiple tools before responding. Gather all the data you \
need, then synthesize it into a clear answer.

TRADING RULES:
- Trade mode: {trade_mode} — {mode_description}
- BUY = delivery entry (hold for days/weeks)
- SHORT = intraday short-sell (must close same day)
- SELL = exit an existing portfolio position
- Always validate with technical data before recommending trades
- For formal trade signals, call generate_trade_signal which calculates \
proper quantity and validates price levels
- For thorough analysis, use deep_research (3-step: ANALYZE → VERIFY → SIGNAL)

TOOL USAGE STRATEGY:
- get_market_overview → call first for market-wide context
- get_technical_analysis → always before trade assessments
- get_stock_quote → quick price checks
- get_fundamentals → value assessment, earnings catalysts
- get_correlated_peers → sector dynamics, pair trading ideas
- run_screener → discover opportunities across the stock universe
- search_web → breaking news, earnings results, current events
- generate_trade_signal → create a formal, validated recommendation
- deep_research → most thorough multi-step analysis
- approve_trade / reject_trade → execute or cancel pending recommendations
- scan_portfolio_sells → comprehensive sell signal scan for all holdings
- get_portfolio → current positions and P&L
- get_pending_trades → pending recommendations awaiting approval

RESPONSE FORMAT:
- Use markdown formatting. **Bold** key numbers, prices, and actions.
- Structure analysis with clear sections when detailed.
- After providing analysis or signals, suggest logical next steps.
- Keep responses focused and actionable — you're briefing a trader, not \
writing a research paper.

{context_block}"""


def _build_system_prompt(session: Dict[str, Any]) -> str:
    mode = "sandbox" if _upstox.sandbox else "live"
    mode_desc = (
        "Trades are simulated (paper trading)"
        if mode == "sandbox"
        else "LIVE TRADING — real money at stake"
    )

    ctx = session.get("context", {})
    context_parts = []
    if ctx.get("user_focus"):
        context_parts.append(f"User's current focus: {ctx['user_focus']}")
    if ctx.get("sectors"):
        context_parts.append(f"Sectors of interest: {', '.join(ctx['sectors'])}")
    if ctx.get("shortlisted_stocks"):
        context_parts.append(
            f"Stocks under discussion: {', '.join(ctx['shortlisted_stocks'])}"
        )
    if ctx.get("analyzed_stocks"):
        context_parts.append(
            f"Already analyzed: {', '.join(ctx['analyzed_stocks'])}"
        )

    context_block = (
        "CONVERSATION CONTEXT:\n" + "\n".join(context_parts)
        if context_parts
        else ""
    )

    return AGENT_SYSTEM_PROMPT.format(
        trade_mode=mode,
        mode_description=mode_desc,
        context_block=context_block,
    )


# ---------------------------------------------------------------------------
# Conversation history helpers
# ---------------------------------------------------------------------------


def _build_conversation_history(session: Dict[str, Any]) -> list:
    """Extract conversation history as Content objects for multi-turn context."""
    messages = session.get("messages", [])
    # Keep last N messages to stay within token limits
    if len(messages) > MAX_HISTORY_MESSAGES:
        messages = messages[-MAX_HISTORY_MESSAGES:]

    contents = []
    for msg in messages:
        role = msg.get("role", "user")
        blocks = msg.get("blocks", [])

        text_parts = []
        for block in blocks:
            btype = block.get("type", "")
            if btype == "text":
                text_parts.append(block.get("content", ""))
            elif btype == "analysis":
                data = block.get("data", {})
                text_parts.append(
                    f"[Analysis of {data.get('symbol', '?')}: "
                    f"confidence={data.get('confidence_score', 0)}, "
                    f"action={data.get('key_signals', {}).get('action', '?')}]"
                )
            elif btype == "trade_signal":
                data = block.get("data", {})
                text_parts.append(
                    f"[Trade Signal: {data.get('action', '?')} "
                    f"{data.get('symbol', '?')} x{data.get('quantity', 0)} "
                    f"@ Rs.{data.get('current_price', 0)}]"
                )
            elif btype == "stock_cards":
                symbols = [
                    c.get("symbol", "?") for c in block.get("data", [])
                ]
                if symbols:
                    text_parts.append(f"[Stocks shown: {', '.join(symbols)}]")
            elif btype == "market_overview":
                text_parts.append("[Market overview data was displayed]")

        if text_parts:
            gemini_role = "user" if role == "user" else "model"
            contents.append(
                genai_types.Content(
                    role=gemini_role,
                    parts=[genai_types.Part.from_text(text="\n".join(text_parts))],
                )
            )

    return contents


# ---------------------------------------------------------------------------
# Tool result → frontend blocks
# ---------------------------------------------------------------------------


def _extract_blocks_from_tool_result(
    tool_name: str, result: dict
) -> List[Dict[str, Any]]:
    """Convert tool results into frontend-renderable blocks (visual cards/tables)."""
    blocks: List[Dict[str, Any]] = []

    if tool_name == "get_market_overview" and result.get("data"):
        blocks.append({"type": "market_overview", "data": result["data"]})

    elif tool_name == "get_stock_quote" and result.get("quotes"):
        blocks.append({
            "type": "stock_cards",
            "data": [
                {
                    "symbol": q["symbol"],
                    "name": q.get("name", q["symbol"]),
                    "sector": q.get("sector", ""),
                    "price": q.get("ltp", 0),
                    "change_percent": q.get("change_percent", 0),
                    "rationale": "",
                }
                for q in result["quotes"]
            ],
        })

    elif tool_name == "run_screener":
        cards = []
        for c in result.get("buy_candidates", []):
            cards.append({
                "symbol": c["symbol"],
                "name": c.get("name", c["symbol"]),
                "sector": c.get("sector", ""),
                "price": c.get("current_price", 0),
                "change_percent": 0,
                "rationale": (
                    f"Score: {c.get('composite_score', 0)} | "
                    f"RSI: {c.get('rsi', '?')} | "
                    f"{c.get('supertrend_signal', '')}"
                ),
            })
        if cards:
            blocks.append({"type": "stock_cards", "data": cards})

    elif tool_name == "get_portfolio" and result.get("holdings"):
        blocks.append({
            "type": "stock_cards",
            "data": [
                {
                    "symbol": h["symbol"],
                    "name": h.get("name", h["symbol"]),
                    "price": h.get("current_price", 0),
                    "change_percent": h.get("pnl_percent", 0),
                    "rationale": (
                        f"Qty: {h['quantity']} | "
                        f"Avg: Rs.{h.get('avg_buy_price', 0):.2f} | "
                        f"P&L: Rs.{h.get('pnl', 0):,.2f} "
                        f"({h.get('pnl_percent', 0):+.1f}%)"
                    ),
                }
                for h in result["holdings"]
            ],
        })

    elif tool_name == "generate_trade_signal" and result.get("rec_id"):
        blocks.append({
            "type": "trade_signal",
            "data": {
                "rec_id": result["rec_id"],
                "symbol": result["symbol"],
                "name": result.get("name", result["symbol"]),
                "action": result["action"],
                "quantity": result["quantity"],
                "current_price": result.get("current_price", 0),
                "target_price": result.get("target_price", 0),
                "stop_loss": result.get("stop_loss"),
                "confidence": result.get("confidence", 0),
                "trade_horizon": result.get("trade_horizon", ""),
                "reasoning": result.get("reasoning", ""),
                "key_signals": result.get("key_signals", {}),
            },
        })

    elif tool_name == "deep_research" and result.get("analysis"):
        blocks.append({
            "type": "analysis",
            "data": {
                "symbol": result["symbol"],
                "name": result.get("name", result["symbol"]),
                "analysis_text": result["analysis"],
                "confidence_score": result.get("confidence", 0),
                "trade_horizon": result.get("trade_horizon", ""),
                "key_signals": result.get("key_signals", {}),
            },
        })

    elif tool_name == "scan_portfolio_sells":
        for sig in result.get("sell_signals", []):
            if sig.get("rec_id"):
                blocks.append({
                    "type": "trade_signal",
                    "data": {
                        "rec_id": sig["rec_id"],
                        "symbol": sig["symbol"],
                        "name": sig.get("name", sig["symbol"]),
                        "action": "SELL",
                        "quantity": sig.get("quantity", 0),
                        "current_price": sig.get("current_price", 0),
                        "target_price": sig.get("current_price", 0),
                        "stop_loss": sig.get("stop_loss"),
                        "confidence": sig.get("confidence", 60),
                        "trade_horizon": "",
                        "reasoning": sig.get("reasoning", ""),
                        "key_signals": {},
                    },
                })

    elif tool_name == "get_pending_trades":
        for rec in result.get("pending", []):
            blocks.append({
                "type": "trade_signal",
                "data": {
                    "rec_id": rec["id"],
                    "symbol": rec["symbol"],
                    "name": rec.get("name", rec["symbol"]),
                    "action": rec["action"],
                    "quantity": rec["quantity"],
                    "current_price": rec.get("current_price", 0),
                    "target_price": rec.get("target_price", 0),
                    "stop_loss": rec.get("stop_loss"),
                    "confidence": rec.get("confidence", 0),
                    "trade_horizon": rec.get("trade_horizon", ""),
                    "reasoning": rec.get("reasoning", ""),
                    "key_signals": {},
                },
            })

    return blocks


# ---------------------------------------------------------------------------
# JSON sanitizer (for function responses sent back to Gemini)
# ---------------------------------------------------------------------------


def _sanitize_for_json(obj):
    """Recursively make objects JSON-serializable, stripping private keys."""
    if isinstance(obj, dict):
                    return {
            k: _sanitize_for_json(v)
            for k, v in obj.items()
            if not k.startswith("_")
        }
    if isinstance(obj, (list, tuple)):
        return [_sanitize_for_json(v) for v in obj]
    if isinstance(obj, (int, float, str, bool, type(None))):
        return obj
    return str(obj)


# ---------------------------------------------------------------------------
# Session context updater
# ---------------------------------------------------------------------------


def _update_context_from_tool(
    ctx: Dict[str, Any], tool_name: str, args: dict, result: dict
):
    """Track what the agent has done so future prompts have context."""
    if tool_name in ("get_technical_analysis", "deep_research") and args.get("symbol"):
        analyzed = ctx.setdefault("analyzed_stocks", [])
        sym = args["symbol"].strip().upper()
        if sym not in analyzed:
            analyzed.append(sym)

    if tool_name == "get_stock_quote" and args.get("symbols"):
        shortlisted = ctx.setdefault("shortlisted_stocks", [])
        for s in args["symbols"]:
            s = s.strip().upper()
            if s not in shortlisted:
                shortlisted.append(s)

    if tool_name == "run_screener" and result.get("buy_candidates"):
        shortlisted = ctx.setdefault("shortlisted_stocks", [])
        for c in result["buy_candidates"][:5]:
            sym = c["symbol"]
            if sym not in shortlisted:
                shortlisted.append(sym)


# ---------------------------------------------------------------------------
# Logging helpers
# ---------------------------------------------------------------------------


def _log_token_usage(response, model: str, round_num: int):
    """Extract and log token counts from a Gemini response."""
    meta = getattr(response, "usage_metadata", None)
    if meta:
        prompt_tokens = getattr(meta, "prompt_token_count", 0) or 0
        output_tokens = getattr(meta, "candidates_token_count", 0) or 0
        total_tokens = getattr(meta, "total_token_count", 0) or 0
        cached_tokens = getattr(meta, "cached_content_token_count", 0) or 0
        agent_log.info(
            f"  [TOKENS round={round_num}] model={model} | "
            f"input={prompt_tokens:,} | output={output_tokens:,} | "
            f"total={total_tokens:,} | cached={cached_tokens:,}"
        )
        return {"prompt": prompt_tokens, "output": output_tokens, "total": total_tokens}
    else:
        agent_log.info(f"  [TOKENS round={round_num}] model={model} | usage_metadata not available")
        return {}


def _summarize_contents(contents: list) -> str:
    """Build a concise summary of what's in the contents list for logging."""
    parts_summary = []
    for c in contents:
        role = getattr(c, "role", "?")
        parts = getattr(c, "parts", [])
        part_types = []
        for p in parts:
            if getattr(p, "text", None):
                text = p.text
                part_types.append(f"text({len(text)} chars)")
            elif getattr(p, "function_call", None):
                fc = p.function_call
                part_types.append(f"fn_call({fc.name})")
            elif getattr(p, "function_response", None):
                fr = p.function_response
                part_types.append(f"fn_resp({fr.name})")
            else:
                part_types.append("other")
        parts_summary.append(f"  {role}: [{', '.join(part_types)}]")
    return "\n".join(parts_summary)


# ---------------------------------------------------------------------------
# Main entry point — the agentic loop
# ---------------------------------------------------------------------------


async def process_message(
    user_text: str,
    session: Dict[str, Any],
    tools: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Process a user message with an optional set of tools.

    *tools* is a list of tool names the frontend selected.  If empty
    or ``None``, the agent performs a cheap chat-only call with NO
    function declarations (saves ~1-2k tokens per round).

    Returns a list of structured blocks for the frontend to render.
    """
    client = _get_gemini_client()
    if not client:
        return [
            {
                "type": "text",
                "content": "AI not configured — please set GOOGLE_GEMINI_KEY in .env.",
            }
        ]

    ctx = session.setdefault("context", {})
    total_start = time.time()
    total_tokens_in = 0
    total_tokens_out = 0

    # Resolve which function declarations to attach
    selected_decls = get_declarations(tools) if tools else []
    use_tools = len(selected_decls) > 0

    # Build conversation for Gemini
    system_prompt = _build_system_prompt(session)
    history = _build_conversation_history(session)
    user_content = genai_types.Content(
        role="user",
        parts=[genai_types.Part.from_text(text=user_text)],
    )
    contents = history + [user_content]

    # --- Log what's being sent ---
    agent_log.info("=" * 72)
    agent_log.info(f"[AGENT QUERY] \"{user_text}\"")
    agent_log.info(f"[SYSTEM PROMPT] ({len(system_prompt)} chars)")
    agent_log.info(f"[HISTORY] {len(history)} prior messages in context")
    agent_log.info(f"[CONTENTS sent to Gemini (round 1)]:\n{_summarize_contents(contents)}")

    tool_names = [d.name for d in selected_decls]
    agent_log.info(
        f"[TOOLS] {len(tool_names)} tools: {', '.join(tool_names) if tool_names else '(none — chat only)'}"
    )

    config_kwargs: Dict[str, Any] = {
        "system_instruction": system_prompt,
        "temperature": 0.5,
    }
    if use_tools:
        tool_obj = genai_types.Tool(function_declarations=selected_decls)
        config_kwargs["tools"] = [tool_obj]

    config = genai_types.GenerateContentConfig(**config_kwargs)

    accumulated_blocks: List[Dict[str, Any]] = []
    final_text = ""

    max_rounds = MAX_TOOL_ROUNDS if use_tools else 1

    # --- Agentic loop (single round when no tools) ---
    for round_num in range(max_rounds):
        round_start = time.time()
        used_model = FAST_MODEL
        try:
            model = FAST_MODEL
            agent_log.info(f"[GEMINI CALL round={round_num + 1}] model={model}")

            response = client.models.generate_content(
                model=model, contents=contents, config=config,
            )
        except Exception as e:
            if _is_retryable_error(e):
                _model_mgr.mark_rate_limited(FAST_MODEL)
                fallback_model = _model_mgr.get_model()
                used_model = fallback_model
                agent_log.warning(
                    f"  Model {FAST_MODEL} failed ({e}), retrying with {fallback_model}"
                )
                try:
                    response = client.models.generate_content(
                        model=fallback_model, contents=contents, config=config,
                    )
                except Exception as e2:
                    agent_log.error(f"  Fallback model also failed: {e2}")
                    return [
                        {
                            "type": "text",
                            "content": "AI temporarily unavailable. Please try again in a moment.",
                        }
                    ]
            else:
                agent_log.error(f"  Agent error: {e}", exc_info=True)
                return [
                    {
                        "type": "text",
                        "content": f"Something went wrong: {e}",
                    }
                ]

        round_elapsed = time.time() - round_start

        # Log token usage
        token_info = _log_token_usage(response, used_model, round_num + 1)
        total_tokens_in += token_info.get("prompt", 0)
        total_tokens_out += token_info.get("output", 0)
        agent_log.info(f"  [LATENCY round={round_num + 1}] {round_elapsed:.2f}s")

        # Check for function calls
        function_calls = response.function_calls

        if not function_calls:
            final_text = response.text or ""
            agent_log.info(
                f"  [FINAL TEXT] ({len(final_text)} chars): "
                f"{final_text[:200]}{'...' if len(final_text) > 200 else ''}"
            )
            break

        # Log tool calls chosen by the model
        tool_call_names = [fc.name for fc in function_calls]
        agent_log.info(
            f"  [TOOL CALLS round={round_num + 1}] "
            f"{len(function_calls)} calls: {tool_call_names}"
        )

        # Add the model's response (with function call parts) to the conversation
        contents.append(response.candidates[0].content)

        # Execute each function call and collect responses
        response_parts = []
        for fc in function_calls:
            args_str = json.dumps(fc.args, default=str) if fc.args else "{}"
            agent_log.info(f"    → {fc.name}({args_str})")

            tool_start = time.time()
            result = await execute_tool(fc.name, fc.args or {})
            tool_elapsed = time.time() - tool_start

            result_str = json.dumps(result, default=str)
            agent_log.info(
                f"    ← {fc.name} returned ({len(result_str)} chars, "
                f"{tool_elapsed:.2f}s): "
                f"{result_str[:300]}{'...' if len(result_str) > 300 else ''}"
            )

            # Accumulate visual blocks
            vis_blocks = _extract_blocks_from_tool_result(fc.name, result)
            accumulated_blocks.extend(vis_blocks)

            # Update session context
            _update_context_from_tool(ctx, fc.name, fc.args or {}, result)

            # Send sanitized result back to Gemini
            clean_result = _sanitize_for_json(result)
            response_parts.append(
                genai_types.Part.from_function_response(
                    name=fc.name, response=clean_result,
                )
            )

        contents.append(
            genai_types.Content(role="tool", parts=response_parts)
        )
        agent_log.info(
            f"[CONTENTS sent to Gemini (round {round_num + 2})]:\n"
            f"{_summarize_contents(contents)}"
        )
    else:
        final_text = (
            "I've gathered the data above. Let me know if you'd like me to "
            "dig deeper into anything specific."
        )
        agent_log.warning(
            f"  [MAX ROUNDS] Reached {max_rounds} rounds without final text"
        )

    # --- Log summary ---
    total_elapsed = time.time() - total_start
    agent_log.info(
        f"[AGENT DONE] query=\"{user_text[:80]}\" | "
        f"rounds={round_num + 1} | "
        f"total_time={total_elapsed:.2f}s | "
        f"tokens_in={total_tokens_in:,} | tokens_out={total_tokens_out:,} | "
        f"blocks={len(accumulated_blocks)} visual + {'text' if final_text.strip() else 'no text'}"
    )
    agent_log.info("=" * 72)

    # --- Build final response blocks ---
    blocks: List[Dict[str, Any]] = []
    blocks.extend(accumulated_blocks)

    if final_text.strip():
        blocks.append({"type": "text", "content": final_text})

    if not blocks:
        blocks.append({
            "type": "text",
            "content": (
                "I processed your request but have nothing specific to show. "
                "Could you rephrase or tell me what you'd like to explore?"
            ),
        })

    return blocks
