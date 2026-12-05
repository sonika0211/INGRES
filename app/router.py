"""Intent routing and follow-up question rewriting for the INGRES chatbot."""
from __future__ import annotations

import json
import re
from typing import Any, Callable

VALID_INTENTS = ("SQL", "RAG", "BOTH", "CHITCHAT", "OUT_OF_SCOPE")

OUT_OF_SCOPE_EXPLANATION = (
    "I can only answer questions about India's **2020 block-level CGWB groundwater assessment** "
    "(recharge, natural discharge, net availability, irrigation/domestic/industrial extraction, "
    "stage of extraction, and official category across 7,274 blocks in India) as well as CGWB "
    "definitions and estimation methodology. I do **not** have live or historical water-level "
    "(depth-to-water) measurements, rainfall records, multi-year time series, future forecasts, "
    "or data outside India."
)

CHITCHAT_HELP = (
    "Hello! I'm the **INGRES Virtual Assistant** for India's 2020 groundwater resource assessment. "
    "Ask me about block-, district-, or state-level groundwater extraction, recharge, and categories "
    "(Safe, Semi-Critical, Critical, Over-Exploited), or ask about CGWB assessment concepts and methodology."
)

ROUTER_SYSTEM = """Classify the user's question about Indian groundwater into ONE JSON object.
Allowed intents:
- "SQL": queries asking for counts, lists, rankings, sums, averages, comparisons, or lookups of Indian blocks, districts, or states in the 2020 groundwater assessment.
- "RAG": conceptual questions asking for definitions, classifications, thresholds, or CGWB / GEC-2015 methodology (e.g. "what does Over-Exploited mean", "how is groundwater recharge estimated").
- "BOTH": questions that need BOTH database numbers/lists AND conceptual explanation/methodology from CGWB documents.
- "CHITCHAT": greetings, thanks, or asking what this assistant can do.
- "OUT_OF_SCOPE": water levels / depth to water table, rainfall, future forecasts or predictions, years other than 2020 or historical trends, places outside India, or unrelated general trivia.

Output ONLY valid JSON with keys "intent" and "reason", e.g.:
{"intent": "SQL", "reason": "asks for block count in a state"}"""

REWRITER_SYSTEM = """Rewrite a follow-up question into a single standalone question using the conversation history.
Rules:
- Keep place names, metrics, and constraints from the recent turns when the follow-up omits them.
- Do NOT answer the question. Do NOT invent new metrics or years.
- Preserve the user's intent (whether it is a data query, definition question, or out-of-scope).
- Output ONLY the rewritten standalone question on one line."""

_FOLLOWUP_START = re.compile(
    r"^(?:and|or|but|also|what about|how about|show only|only|filter|sort|top|just|same|which of|in )\b",
    re.IGNORECASE,
)
_FOLLOWUP_TOKENS = re.compile(
    r"\b(?:it|its|they|them|their|theirs|those|these|that|this|there|ones|one|same|also|instead|above|previous)\b",
    re.IGNORECASE,
)


def needs_rewrite(question: str, history: list[dict[str, str]] | None) -> bool:
    """Return True if `question` appears to depend on prior turns."""
    if not history:
        return False
    q = question.strip()
    if not q:
        return False
    if _FOLLOWUP_START.search(q) or _FOLLOWUP_TOKENS.search(q):
        return True
    words = re.findall(r"\w+", q)
    # Very short queries after an existing turn are usually elliptic follow-ups ("in Tamil Nadu?", "top 5?")
    return len(words) < 6


def rewrite_followup(
    question: str,
    history: list[dict[str, str]] | None,
    llm_fn: Callable[[str, str], str],
) -> tuple[str, bool]:
    """Rewrite a follow-up question to be standalone if needed.

    Returns (final_question, was_rewritten).
    """
    q = question.strip()
    if not needs_rewrite(q, history):
        return q, False

    recent = (history or [])[-6:]
    lines = []
    for turn in recent:
        role = "User" if turn.get("role") == "user" else "Assistant"
        content = str(turn.get("content", "")).strip().splitlines()[0][:240]
        if content:
            lines.append(f"{role}: {content}")
    prompt = "Conversation:\n" + "\n".join(lines) + f"\n\nFollow-up: {q}\nStandalone question:"
    try:
        rewritten = llm_fn(REWRITER_SYSTEM, prompt).strip().strip('"').strip("'")
        rewritten = re.sub(r"^(?:Standalone question|Rewritten)\s*:\s*", "", rewritten, flags=re.IGNORECASE).strip()
        if rewritten and len(rewritten) <= 400:
            return rewritten, rewritten.lower() != q.lower()
    except Exception:
        pass
    return q, False


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = re.sub(r"^```(?:json)?|```$", "", str(raw).strip(), flags=re.MULTILINE).strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            return None
    return None


def route_question(question: str, llm_fn: Callable[[str, str], str]) -> dict[str, str]:
    """Classify `question` into SQL | RAG | BOTH | CHITCHAT | OUT_OF_SCOPE.

    Falls back to SQL if the LLM output is invalid or fails.
    """
    q = question.strip()
    if not q:
        return {"intent": "CHITCHAT", "reason": "empty input"}
    try:
        raw = llm_fn(ROUTER_SYSTEM, f"Question: {q}\nJSON:")
        parsed = _extract_json(raw)
        if parsed:
            intent = str(parsed.get("intent", "")).strip().upper()
            if intent in VALID_INTENTS:
                return {"intent": intent, "reason": str(parsed.get("reason", "")).strip()}
    except Exception:
        pass
    return {"intent": "SQL", "reason": "fallback to SQL on router parse/call failure"}
