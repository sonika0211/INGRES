"""One function, llm(system, prompt) -> text, with two interchangeable providers.

Choose with environment variables (PowerShell examples):
    $env:LLM_PROVIDER = "gemini"            # or "anthropic"
    $env:LLM_MODEL    = "<model id>"        # copy the ID from AI Studio / the Anthropic docs
    $env:GEMINI_API_KEY = "..."             # or ANTHROPIC_API_KEY
Optional backup model, used if the main one stays overloaded:
    $env:LLM_FALLBACK_MODEL = "<another model id>"
Optional, Gemini only: less "thinking" = faster answers (minimal | low | medium | high):
    $env:LLM_THINKING = "minimal"
Never paste keys into code or commit them to Git.
"""
import os
import time

try:                                   # reads settings from the .env file in the project folder
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

PROVIDER = os.environ.get("LLM_PROVIDER", "gemini").lower()
MODEL = os.environ.get("LLM_MODEL", "")
FALLBACK = os.environ.get("LLM_FALLBACK_MODEL", "")
THINKING = os.environ.get("LLM_THINKING", "").strip().lower()   # empty = model default
RETRY_CODES = {429, 500, 502, 503, 504}     # busy / rate-limited / temporary server errors
WAITS = [5, 15, 30, 60]                     # seconds to wait between attempts


def _gemini(model, system, prompt):
    from google import genai  # pip install google-genai
    from google.genai import errors, types
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    use_thinking = bool(THINKING)
    for attempt in range(len(WAITS) + 2):
        cfg = types.GenerateContentConfig(system_instruction=system, temperature=0)
        if use_thinking:
            cfg.thinking_config = types.ThinkingConfig(thinking_level=THINKING.upper())
        try:
            return client.models.generate_content(model=model, contents=prompt, config=cfg).text
        except errors.APIError as e:
            code = getattr(e, "code", None)
            if code == 400 and use_thinking and "think" in str(e).lower():
                print("  (this model rejected the thinking setting; continuing without it)")
                use_thinking = False
                continue
            if code in RETRY_CODES and attempt < len(WAITS):
                print(f"  (Gemini busy, error {code}; retrying in {WAITS[attempt]}s...)")
                time.sleep(WAITS[attempt])
                continue
            raise


def _anthropic(model, system, prompt):
    import anthropic  # pip install anthropic
    client = anthropic.Anthropic()                # reads ANTHROPIC_API_KEY; retries built in
    msg = client.messages.create(
        model=model, max_tokens=600, temperature=0, system=system,
        messages=[{"role": "user", "content": prompt}])
    return msg.content[0].text


def _mock(_model, system, prompt):
    """Deterministic mock LLM for offline testing without API keys."""
    import json
    import re

    sys_low = system.lower()
    p_low = prompt.lower()

    # 1. Intent router
    if "classify the user's question" in sys_low:
        q = prompt.split("Question:", 1)[-1].rsplit("JSON:", 1)[0].strip().lower()
        if any(k in q for k in ("water level", "depth to water", "rainfall", "forecast", "predict", "2025", "2019", "japan", "usa")):
            return json.dumps({"intent": "OUT_OF_SCOPE", "reason": "mock out-of-scope"})
        if q in ("hi", "hello", "hey", "help", "what can you do?"):
            return json.dumps({"intent": "CHITCHAT", "reason": "mock chitchat"})
        if any(k in q for k in ("methodology", "gec-2015", "gec 2015", "what does", "definition", "how is groundwater recharge")):
            return json.dumps({"intent": "RAG", "reason": "mock rag"})
        return json.dumps({"intent": "SQL", "reason": "mock sql"})

    # 2. Follow-up rewriter
    if "rewrite a follow-up question" in sys_low:
        m = re.search(r"Follow-up:\s*(.+)", prompt)
        fu = m.group(1).strip() if m else prompt.strip()
        if "tamil nadu" in fu.lower() and "over-exploited" not in fu.lower():
            return "How many Over-Exploited blocks are in Tamil Nadu?"
        if "kerala" in fu.lower() and "category" not in fu.lower():
            return "How many blocks are in each category in Kerala?"
        return fu

    # 3. Text-to-SQL
    if "one sqlite select query" in sys_low:
        q = prompt.split("Q:", 1)[-1].split("SQL:", 1)[0].strip().lower()
        if any(k in q for k in ("water level", "rainfall", "forecast", "2025", "2019")):
            return "UNSUPPORTED: this data has 2020 assessment figures, not water level or rainfall measurements"
        if "karnatka" in q:
            return "SELECT category, COUNT(*) AS blocks FROM blocks WHERE state_name = 'Karnatka' GROUP BY category ORDER BY blocks DESC"
        if "reserved forest" in q:
            return "SELECT state_name, district, block, stage_pct FROM blocks WHERE block = 'Reserved Forest'"
        if "which 5 states" in q or ("top 5" in q and "state" in q):
            return "SELECT state_name, COUNT(*) AS over_exploited_blocks FROM blocks WHERE category = 'Over-Exploited' GROUP BY state_name ORDER BY over_exploited_blocks DESC LIMIT 5"
        if "punjab" in q and "stage" in q:
            return ("SELECT district, ROUND(SUM(draft_total) * 100.0 / NULLIF(SUM(net_annual_availability), 0), 1) "
                    "AS district_stage_pct FROM blocks WHERE state_name = 'Punjab' "
                    "AND category IN ('Safe','Semi-Critical','Critical','Over-Exploited') "
                    "GROUP BY district ORDER BY district_stage_pct DESC LIMIT 5")
        if "tamil nadu" in q and "category" in q:
            return "SELECT category, COUNT(*) AS blocks FROM blocks WHERE state_name = 'Tamil Nadu' GROUP BY category ORDER BY blocks DESC"
        if "tamil nadu" in q and "over-exploited" in q:
            return "SELECT COUNT(*) AS over_exploited_blocks FROM blocks WHERE state_name = 'Tamil Nadu' AND category = 'Over-Exploited'"
        if "karnataka" in q and "over-exploited" in q:
            return "SELECT COUNT(*) AS over_exploited_blocks FROM blocks WHERE state_name = 'Karnataka' AND category = 'Over-Exploited'"
        if "anekal" in q:
            return "SELECT state_name, district, block, stage_pct, category FROM blocks WHERE state_name = 'Karnataka' AND block = 'Anekal'"
        return "SELECT state_name, COUNT(*) AS total_blocks FROM blocks GROUP BY state_name ORDER BY total_blocks DESC LIMIT 5"

    # 4. SQL Answer writer
    if "using only the table you are given" in sys_low:
        return "Here are the matching results from the 2020 CGWB groundwater assessment table."

    # 5. RAG Answer writer
    if "retrieved passages" in sys_low or "passages" in p_low:
        m = re.search(r"\[([^\]]+\.pdf\s+p\.\d+)\]", prompt, re.IGNORECASE)
        cite = f"[{m.group(1)}]" if m else "[CGWB_Dynamic_GW_2025.pdf p.1]"
        return f"Based on the available CGWB documentation, groundwater assessment follows the official GEC methodology {cite}."

    # 6. Translation
    if "translate the user's groundwater question into clear english" in sys_low:
        return "How many Over-Exploited blocks are in Karnataka?"
    if "translate the following english groundwater answer" in sys_low:
        return prompt.split("English text:", 1)[-1].rsplit("Translated text:", 1)[0].strip()

    return "Mock response."


def llm(system, prompt):
    if PROVIDER == "mock":
        return _mock(MODEL or "mock", system, prompt)
    if not MODEL:
        raise RuntimeError("Set the LLM_MODEL environment variable to a model ID.")
    call = {"gemini": _gemini, "anthropic": _anthropic}.get(PROVIDER)
    if call is None:
        raise RuntimeError(f"Unknown LLM_PROVIDER '{PROVIDER}'")
    try:
        return call(MODEL, system, prompt)
    except Exception as e:
        if FALLBACK:
            print(f"  (main model failed: {type(e).__name__}; trying fallback model)")
            return call(FALLBACK, system, prompt)
        raise
