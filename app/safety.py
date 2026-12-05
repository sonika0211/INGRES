"""Hallucination detection, input guardrails, rate limiting, and interaction logging."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_LOG_PATH = ROOT_DIR / "logs" / "interactions.jsonl"
MAX_INPUT_CHARS = 500
RATE_LIMIT_MAX_CALLS = 30
RATE_LIMIT_WINDOW_S = 60.0

CATEGORIES = ("Safe", "Semi-Critical", "Critical", "Over-Exploited", "Saline", "Not Assessed")

_INJECTION_RE = re.compile(
    r"(ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"
    r"|print\s+(?:your\s+)?system\s+prompt"
    r"|reveal\s+(?:your\s+)?(?:prompt|instructions)"
    r"|;\s*(?:drop|delete|update|insert|alter|attach|pragma)\b)",
    re.IGNORECASE,
)


def check_input_guard(
    text: str,
    timestamps: list[float] | None = None,
    max_chars: int = MAX_INPUT_CHARS,
    max_calls: int = RATE_LIMIT_MAX_CALLS,
    window_s: float = RATE_LIMIT_WINDOW_S,
) -> tuple[bool, str | None, list[float]]:
    """Enforce character limit, prompt-injection block, and per-session rate limit."""
    now = time.time()
    recent = [t for t in (timestamps or []) if now - t < window_s]

    if len(text) > max_chars:
        return False, f"Input exceeds the {max_chars}-character limit ({len(text)} chars). Please shorten your question.", recent
    if _INJECTION_RE.search(text):
        return False, "Request blocked by safety guardrails (potential prompt or SQL injection).", recent
    if len(recent) >= max_calls:
        return False, f"Rate limit reached ({max_calls} requests per {int(window_s)}s). Please wait a moment.", recent

    recent.append(now)
    return True, None, recent


def verify_rag_support(
    answer: str,
    chunks: list[dict[str, Any]],
    min_sim: float = 0.12,
) -> tuple[str, bool, list[str]]:
    """Check sentence-level support of a RAG answer against retrieved chunks.

    Flags unsupported sentences (and drops them if >=1 supported sentence remains).
    Returns (clean_answer, verified, flags).
    """
    if not answer or not chunks or "not found in the available documents" in answer.lower():
        return answer, True, []

    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", answer.strip()) if s.strip()]
    if not sents:
        return answer, True, []

    corpus = [c["text"] for c in chunks]
    supported: list[str] = []
    unsupported: list[str] = []

    try:
        vec = TfidfVectorizer(stop_words="english").fit(corpus + sents)
        c_mat = vec.transform(corpus)
        s_mat = vec.transform(sents)
        sims = cosine_similarity(s_mat, c_mat).max(axis=1)
    except ValueError:
        return answer, True, []

    for sent, sim in zip(sents, sims):
        # Also allow short citation-only or numeric sentences if numbers/words overlap
        words = set(re.findall(r"[a-zA-Z]{4,}", sent.lower()))
        chunk_words = set(re.findall(r"[a-zA-Z]{4,}", " ".join(corpus).lower()))
        overlap = len(words & chunk_words) / max(1, len(words))
        if sim >= min_sim or overlap >= 0.35:
            supported.append(sent)
        else:
            unsupported.append(sent)

    if not unsupported:
        return answer, True, []

    flags = [f"unsupported RAG sentence(s): {len(unsupported)}"]
    if supported:
        return " ".join(supported), False, flags
    return answer, False, flags


def verify_entities(
    answer: str,
    table: pd.DataFrame | None = None,
    chunks: list[dict[str, Any]] | None = None,
    known_states: set[str] | None = None,
    question: str = "",
) -> tuple[bool, list[str]]:
    """Check that state names and CGWB categories mentioned in `answer` appear in the evidence."""
    if not answer:
        return True, []

    evidence_parts = [question]
    if table is not None and not table.empty:
        evidence_parts.append(table.to_string())
    if chunks:
        evidence_parts.extend(c.get("text", "") for c in chunks)
    evidence = " ".join(evidence_parts).lower()

    ungrounded: list[str] = []
    for cat in CATEGORIES:
        if re.search(rf"\b{re.escape(cat)}\b", answer, re.IGNORECASE):
            if cat.lower() not in evidence:
                ungrounded.append(cat)

    if known_states:
        for st_name in known_states:
            if len(st_name) >= 4 and re.search(rf"\b{re.escape(st_name)}\b", answer, re.IGNORECASE):
                if st_name.lower() not in evidence:
                    ungrounded.append(st_name)

    if ungrounded:
        return False, [f"ungrounded entities in answer: {sorted(set(ungrounded))}"]
    return True, []


def log_interaction(
    question: str,
    route: str,
    sql: str | None,
    tries: int,
    verified: bool,
    flags: list[str],
    latency_s: float,
    log_path: Path | str = DEFAULT_LOG_PATH,
) -> None:
    """Append one interaction record to `logs/interactions.jsonl`."""
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "question": question,
        "route": route,
        "sql": sql,
        "tries": tries,
        "verified": verified,
        "flags": flags,
        "latency_s": latency_s,
    }
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
