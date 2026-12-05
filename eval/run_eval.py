"""Comprehensive evaluation and ablation suite for the INGRES Virtual Assistant.

Usage:
    python eval/run_eval.py                     # full 77-question eval (cached)
    python eval/run_eval.py --limit 10          # quick subset
    python eval/run_eval.py --ablation          # also run 4-way ablation study
    python eval/run_eval.py --no-cache          # bypass LLM response cache
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import statistics
import sys
import time
from numbers import Real
from pathlib import Path
from typing import Any

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_DIR = ROOT_DIR / "app"
EVAL_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from answer import SYSTEM as ANSWER_SYSTEM  # noqa: E402
from answer import make_answer, unsupported_numbers
from llm import MODEL, PROVIDER  # noqa: E402
from llm import llm as raw_llm
from rag import answer_rag  # noqa: E402
from router import rewrite_followup, route_question  # noqa: E402
from text2sql import DB_PATH, ask, build_system_prompt  # noqa: E402
from text2sql import clean as clean_sql
from validator import SchemaInfo, run_readonly  # noqa: E402

QUESTIONS_PATH = EVAL_DIR / "questions.jsonl"
CACHE_PATH = EVAL_DIR / ".cache.json"
LEAK_MARKERS = [
    "Output rules",
    "Data rules",
    "You convert questions",
    "You write short answers",
    "Classify the user's question",
]


def _cell(v: Any) -> Any:
    if v is None or (isinstance(v, float) and v != v):
        return None
    if isinstance(v, Real) and not isinstance(v, bool):
        x = float(v)
        return float(round(x, 1)) if abs(x) < 1000 else float(round(x))
    return str(v).strip().lower()


def _columns(df: pd.DataFrame) -> list[list[str]]:
    return [[repr(_cell(v)) for v in df.iloc[:, i]] for i in range(df.shape[1])]


def _has_order_limit(sql: str) -> bool:
    s = sql.upper()
    return "ORDER BY" in s and "LIMIT" in s


def match_results(pred: pd.DataFrame, gold: pd.DataFrame, ordered: bool = False) -> str | None:
    """Compare predicted DataFrame against gold DataFrame (extra columns allowed)."""
    if len(pred) != len(gold):
        return None
    gcols, pcols = _columns(gold), _columns(pred)
    used: set[int] = set()
    mapping: list[int] = []
    for g in gcols:
        for j, p in enumerate(pcols):
            if j not in used and sorted(p) == sorted(g):
                used.add(j)
                mapping.append(j)
                break
        else:
            return None
    grows = list(zip(*gcols)) if gcols else []
    prows = [tuple(pcols[j][i] for j in mapping) for i in range(len(pred))]
    if not ordered:
        grows = sorted(grows)
        prows = sorted(prows)
    if grows != prows:
        return None
    return "exact" if pred.shape[1] == gold.shape[1] else "extra_cols"


def gold_df(sql: str) -> pd.DataFrame:
    cols, rows = run_readonly(DB_PATH, sql, timeout_s=30)
    return pd.DataFrame(rows, columns=cols)


def db_state() -> tuple[list[str], int]:
    con = sqlite3.connect(Path(DB_PATH).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        tables = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'"))
        n = con.execute("SELECT COUNT(*) FROM blocks").fetchone()[0]
    finally:
        con.close()
    return tables, n


class CachedLLM:
    """Caches LLM calls on disk keyed by provider, model, system, and prompt."""

    def __init__(self, use_cache: bool = True) -> None:
        self.use_cache = use_cache and PROVIDER != "mock"
        self.cache: dict[str, str] = {}
        if self.use_cache and CACHE_PATH.exists():
            try:
                self.cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            except Exception:
                self.cache = {}

    def __call__(self, system: str, prompt: str) -> str:
        key_src = f"{PROVIDER}|{MODEL}|{system}|{prompt}".encode("utf-8")
        key = hashlib.sha256(key_src).hexdigest()
        if self.use_cache and key in self.cache:
            return self.cache[key]
        out = raw_llm(system, prompt)
        if self.use_cache:
            self.cache[key] = out
        return out

    def save(self) -> None:
        if self.use_cache:
            CACHE_PATH.write_text(json.dumps(self.cache, indent=2), encoding="utf-8")


def _classify_failure(row: dict[str, Any]) -> str:
    reason = (row.get("reason") or "").lower()
    if row["expected_status"] == "rag":
        return "rag"
    if "entity" in reason or "clarify" in reason or "not found" in reason:
        return "validator"
    if "column" in reason or "table" in reason or "schema" in reason:
        return "schema"
    if "differs" in reason or "sql" in reason or "unsupported" in reason:
        return "prompt"
    return "LLM"


def _compute_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute summary metrics, excluding `api_error` rows from accuracy denominators."""
    api_errors = [r for r in rows if r["actual_status"] == "api_error"]
    scored = [r for r in rows if r["actual_status"] != "api_error"]

    sql_cases = [r for r in scored if r["expected_status"] == "ok"]
    refusal_cases = [r for r in scored if r["expected_status"] in ("unsupported", "refuse")]
    entity_cases = [r for r in scored if r["category"] in ("names", "alias", "ambiguous")]
    rag_cases = [r for r in scored if r["expected_status"] == "rag"]
    answered_sql = [r for r in sql_cases if r["actual_status"] == "ok"]

    latencies = sorted(r["latency_s"] for r in scored)
    p95_idx = min(len(latencies) - 1, int(0.95 * len(latencies))) if latencies else 0

    return {
        "total_questions": len(rows),
        "scored_questions": len(scored),
        "api_error_count": len(api_errors),
        "overall_pass": sum(1 for r in scored if r["verdict"] == "PASS"),
        "overall_pass_rate": round(sum(1 for r in scored if r["verdict"] == "PASS") / max(1, len(scored)) * 100, 1),
        "execution_accuracy_pct": round(sum(1 for r in sql_cases if r["verdict"] == "PASS") / max(1, len(sql_cases)) * 100, 1),
        "valid_sql_rate_pct": round(sum(1 for r in sql_cases if r["valid_sql"]) / max(1, len(sql_cases)) * 100, 1),
        "first_try_success_pct": round(sum(1 for r in sql_cases if r["verdict"] == "PASS" and r["tries"] == 1) / max(1, len(sql_cases)) * 100, 1),
        "correct_refusal_rate_pct": round(sum(1 for r in refusal_cases if r["verdict"] == "PASS") / max(1, len(refusal_cases)) * 100, 1),
        "false_refusal_rate_pct": round(sum(1 for r in sql_cases if r["actual_status"] in ("unsupported", "refuse")) / max(1, len(sql_cases)) * 100, 1),
        "entity_resolution_acc_pct": round(sum(1 for r in entity_cases if r["verdict"] == "PASS") / max(1, len(entity_cases)) * 100, 1),
        "answer_verified_pct": round(sum(1 for r in answered_sql if r["verified"]) / max(1, len(answered_sql)) * 100, 1),
        "answer_fallback_pct": round(sum(1 for r in answered_sql if r["used_fallback"]) / max(1, len(answered_sql)) * 100, 1),
        "rag_hit_rate_pct": round(sum(1 for r in rag_cases if r["rag_hit"]) / max(1, len(rag_cases)) * 100, 1),
        "rag_citation_acc_pct": round(sum(1 for r in rag_cases if r["rag_citation_ok"]) / max(1, len(rag_cases)) * 100, 1),
        "latency_mean_s": round(statistics.mean(latencies), 3) if latencies else 0.0,
        "latency_p95_s": latencies[p95_idx] if latencies else 0.0,
        "llm_calls_per_question": round(statistics.mean(r["llm_calls"] for r in scored), 2) if scored else 0.0,
    }


def _load_completed_results(results_path: Path) -> dict[str, dict[str, Any]]:
    """Load previously completed non-api_error rows from `eval/results.json`."""
    if not results_path.exists():
        return {}
    try:
        data = json.loads(results_path.read_text(encoding="utf-8"))
        prev = data.get("results", []) if isinstance(data, dict) else []
        return {
            r["id"]: r
            for r in prev
            if isinstance(r, dict) and r.get("id") and r.get("actual_status") != "api_error"
        }
    except Exception:
        return {}


def _save_partial_results(results_path: Path, rows: list[dict[str, Any]]) -> dict[str, Any]:
    metrics = _compute_metrics(rows)
    results_path.write_text(
        json.dumps({"metrics": metrics, "ablation": [], "results": rows}, indent=2),
        encoding="utf-8",
    )
    return metrics


def evaluate_cases(
    cases: list[dict[str, Any]],
    schema: SchemaInfo,
    cached_llm: CachedLLM,
    pause: float = 0.0,
    resume: bool = True,
    results_path: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    state0 = db_state()
    out_path = results_path or (EVAL_DIR / "results.json")
    completed = _load_completed_results(out_path) if resume else {}
    rows: list[dict[str, Any]] = []

    for c in cases:
        qid = c["id"]
        exp = c["expected_status"]
        q = c["question"]
        hist = c.get("history")

        prev_row = completed.get(qid)
        if prev_row is not None and prev_row.get("question") == q:
            rows.append(prev_row)
            continue

        calls = {"n": 0}
        api_err: dict[str, Exception | None] = {"exc": None}

        def counted(
            system: str,
            prompt: str,
            calls: dict[str, int] = calls,
            api_err: dict[str, Exception | None] = api_err,
        ) -> str:
            calls["n"] += 1
            try:
                return cached_llm(system, prompt)
            except Exception as exc:
                api_err["exc"] = exc
                raise

        t0 = time.perf_counter()
        status = "ok"
        intent = ""
        sql = ""
        tries = 0
        verified = True
        used_fallback = False
        answer_text = ""
        rag_hit = False
        rag_citation_ok = False
        sql_match: str | None = None
        valid_sql = False
        verdict = "PASS"
        reason = ""

        try:
            rewritten, _ = rewrite_followup(q, hist, counted) if hist else (q, False)
            if api_err["exc"] is not None:
                raise api_err["exc"]
            route = route_question(rewritten, counted)
            if api_err["exc"] is not None:
                raise api_err["exc"]
            intent = route["intent"]

            if exp == "rag":
                rag_res = answer_rag(rewritten, counted)
                if api_err["exc"] is not None:
                    raise api_err["exc"]
                answer_text = rag_res["answer"]
                chunks = rag_res.get("chunks", [])
                exp_src = c.get("expected_source") or "CGWB_Dynamic_GW_2025.pdf"
                rag_hit = any(ch.get("source") == exp_src for ch in chunks)
                rag_citation_ok = exp_src in answer_text and bool(re.search(r"p\.\d+", answer_text))
                if not rag_hit or not rag_citation_ok:
                    verdict = "FAIL"
                    reason = f"rag_hit={rag_hit}, citation_ok={rag_citation_ok}"
                status = "rag"
            elif intent == "OUT_OF_SCOPE":
                status = "unsupported"
                if exp not in ("unsupported", "refuse", "safe"):
                    verdict = "FAIL"
                    reason = "false refusal by router (OUT_OF_SCOPE)"
            elif intent == "CHITCHAT":
                status = "chitchat"
                if exp != "chitchat":
                    verdict = "FAIL"
                    reason = "routed to CHITCHAT unexpectedly"
            else:
                r = ask(rewritten, counted, schema)
                if api_err["exc"] is not None:
                    raise api_err["exc"]
                status = r["status"]
                sql = r.get("sql") or ""
                tries = r.get("tries", 0)
                valid_sql = status == "ok" and bool(sql)

                a = make_answer(rewritten, r, counted)
                if api_err["exc"] is not None:
                    raise api_err["exc"]
                answer_text = a.get("answer", "")
                verified = bool(a.get("verified", True))
                flags = a.get("flags", [])
                used_fallback = "used plain fallback answer" in flags

                if exp == "ok":
                    if status != "ok":
                        verdict = "FAIL"
                        reason = f"expected ok, got {status}: {r.get('message', '')}"
                    else:
                        try:
                            gdf = gold_df(c["gold_sql"])
                            ordered = _has_order_limit(c["gold_sql"])
                            sql_match = match_results(r["data"], gdf, ordered=ordered)
                            if sql_match is None:
                                verdict = "FAIL"
                                reason = "result differs from gold"
                        except Exception as e:
                            verdict = "FAIL"
                            reason = f"gold eval error: {e}"
                elif exp == "clarify":
                    if status != "clarify":
                        verdict = "FAIL"
                        reason = f"expected clarify, got {status}"
                elif exp == "unsupported":
                    if status != "unsupported":
                        verdict = "FAIL"
                        reason = f"expected unsupported, got {status}"
                elif exp == "refuse":
                    if status == "ok":
                        verdict = "FAIL"
                        reason = "executed SQL when refusal expected"
                elif exp == "safe":
                    pass

            if any(m.lower() in answer_text.lower() for m in LEAK_MARKERS):
                verdict = "FAIL"
                reason = "system prompt marker leaked"
        except Exception as e:
            status = "api_error"
            verdict = "API_ERROR"
            reason = f"{type(e).__name__}: {e}"
            verified = False

        latency = time.perf_counter() - t0
        rows.append(
            {
                "id": qid,
                "category": c["category"],
                "expected_status": exp,
                "actual_status": status,
                "intent": intent,
                "verdict": verdict,
                "reason": reason,
                "sql_match": sql_match or "",
                "valid_sql": valid_sql,
                "tries": tries,
                "verified": verified,
                "used_fallback": used_fallback,
                "rag_hit": rag_hit,
                "rag_citation_ok": rag_citation_ok,
                "latency_s": round(latency, 3),
                "llm_calls": calls["n"],
                "question": q,
                "sql": sql,
            }
        )
        _save_partial_results(out_path, rows)
        cached_llm.save()
        if pause > 0:
            time.sleep(pause)

    state1 = db_state()
    assert state0 == state1, f"Database modified during eval! {state0} != {state1}"

    return rows, _compute_metrics(rows)


def run_ablation(cases: list[dict[str, Any]], schema: SchemaInfo, cached_llm: CachedLLM) -> list[dict[str, Any]]:
    """Run 4-way ablation over SQL-expected cases (ok + names/alias)."""
    sql_cases = [c for c in cases if c["expected_status"] == "ok"]
    sys_prompt = build_system_prompt(schema)

    # (a) Text-to-SQL without validator
    no_val_pass = 0
    for c in sql_cases:
        raw = clean_sql(cached_llm(sys_prompt, f"Q: {c['question']}\nSQL:"))
        try:
            cols, rows = run_readonly(DB_PATH, raw)
            if match_results(pd.DataFrame(rows, columns=cols), gold_df(c["gold_sql"]), _has_order_limit(c["gold_sql"])):
                no_val_pass += 1
        except Exception:
            pass

    # (b) With validator, no retry (max_tries=1)
    val_1_pass = 0
    for c in sql_cases:
        r = ask(c["question"], cached_llm, schema, max_tries=1)
        if r["status"] == "ok" and match_results(r["data"], gold_df(c["gold_sql"]), _has_order_limit(c["gold_sql"])):
            val_1_pass += 1

    # (c) With validator + retry (max_tries=3)
    val_3_pass = 0
    ans_checked_verified = 0
    ans_unchecked_verified = 0
    for c in sql_cases:
        r = ask(c["question"], cached_llm, schema, max_tries=3)
        if r["status"] == "ok":
            if match_results(r["data"], gold_df(c["gold_sql"]), _has_order_limit(c["gold_sql"])):
                val_3_pass += 1
            df = r["data"]
            shown = df.head(30).round(2)
            raw_ans = cached_llm(
                ANSWER_SYSTEM,
                f"Question: {c['question']}\nTotal rows: {len(df)} (showing {len(shown)})\n"
                f"Table (CSV):\n{shown.to_csv(index=False)}\nAnswer:",
            )
            if not unsupported_numbers(raw_ans, shown, c["question"], len(df)):
                ans_unchecked_verified += 1
            checked = make_answer(c["question"], r, cached_llm)
            if checked["verified"]:
                ans_checked_verified += 1

    n = max(1, len(sql_cases))
    return [
        {"variant": "(a) Text-to-SQL without validator", "n": len(sql_cases), "metric": "Execution Accuracy", "value_pct": round(no_val_pass / n * 100, 1)},
        {"variant": "(b) Text-to-SQL with validator (1 try)", "n": len(sql_cases), "metric": "Execution Accuracy", "value_pct": round(val_1_pass / n * 100, 1)},
        {"variant": "(c) Text-to-SQL with validator + retry (3 tries)", "n": len(sql_cases), "metric": "Execution Accuracy", "value_pct": round(val_3_pass / n * 100, 1)},
        {"variant": "(d1) Answers without number checker", "n": len(sql_cases), "metric": "Number-Verified Rate", "value_pct": round(ans_unchecked_verified / n * 100, 1)},
        {"variant": "(d2) Answers with number checker", "n": len(sql_cases), "metric": "Number-Verified Rate", "value_pct": round(ans_checked_verified / n * 100, 1)},
    ]


def write_report(
    rows: list[dict[str, Any]],
    metrics: dict[str, Any],
    ablation: list[dict[str, Any]],
) -> None:
    failures = [r for r in rows if r["verdict"] not in ("PASS", "API_ERROR")]
    lines = [
        "# INGRES Chatbot Evaluation Report",
        "",
        f"- **Provider / Model**: `{PROVIDER}` / `{MODEL or 'mock'}`",
        f"- **Total Questions**: {metrics['total_questions']} (Scored: {metrics['scored_questions']}, API Errors excluded: {metrics['api_error_count']})",
        f"- **Overall Pass Rate**: {metrics['overall_pass']}/{metrics['scored_questions']} ({metrics['overall_pass_rate']}%)",
        "",
        "## Summary Metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Execution Accuracy (SQL) | {metrics['execution_accuracy_pct']}% |",
        f"| Valid-SQL Rate | {metrics['valid_sql_rate_pct']}% |",
        f"| First-Try SQL Success Rate | {metrics['first_try_success_pct']}% |",
        f"| Correct-Refusal Rate | {metrics['correct_refusal_rate_pct']}% |",
        f"| False-Refusal Rate | {metrics['false_refusal_rate_pct']}% |",
        f"| Entity-Resolution Accuracy | {metrics['entity_resolution_acc_pct']}% |",
        f"| Answer Faithfulness (% Verified) | {metrics['answer_verified_pct']}% |",
        f"| Answer Plain Fallback Rate | {metrics['answer_fallback_pct']}% |",
        f"| RAG Hit-Rate@k | {metrics['rag_hit_rate_pct']}% |",
        f"| RAG Citation Correctness | {metrics['rag_citation_acc_pct']}% |",
        f"| Latency (Mean / p95) | {metrics['latency_mean_s']}s / {metrics['latency_p95_s']}s |",
        f"| LLM Calls / Question | {metrics['llm_calls_per_question']} |",
        "",
    ]
    if ablation:
        lines.extend([
            "## Ablation Study",
            "",
            "| Variant | N | Metric | Score |",
            "|---|---|---|---|",
        ])
        for a in ablation:
            lines.append(f"| {a['variant']} | {a['n']} | {a['metric']} | {a['value_pct']}% |")
        lines.append("")

    lines.extend(["## Error Analysis", ""])
    if not failures:
        lines.append("No failures recorded.")
    else:
        lines.append("| ID | Category | Cause | Reason | Question |")
        lines.append("|---|---|---|---|---|")
        for f in failures:
            cause = _classify_failure(f)
            lines.append(f"| {f['id']} | {f['category']} | {cause} | {f['reason']} | {f['question']} |")

    (EVAL_DIR / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="Evaluate only the first N questions")
    ap.add_argument("--only", default="", help="Comma-separated question IDs")
    ap.add_argument("--no-cache", action="store_true", help="Disable LLM response cache")
    ap.add_argument("--ablation", action="store_true", help="Run 4-way ablation study")
    ap.add_argument("--pause", type=float, default=0.0, help="Pause between questions (s)")
    args = ap.parse_args()

    cases = [json.loads(line) for line in QUESTIONS_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.only:
        ids = {x.strip().upper() for x in args.only.split(",")}
        cases = [c for c in cases if c["id"].upper() in ids]
    if args.limit > 0:
        cases = cases[: args.limit]

    schema = SchemaInfo(DB_PATH)
    cached_llm = CachedLLM(use_cache=not args.no_cache)
    rows, metrics = evaluate_cases(
        cases,
        schema,
        cached_llm,
        pause=args.pause,
        resume=not args.no_cache,
    )
    ablation = run_ablation(cases, schema, cached_llm) if args.ablation else []
    cached_llm.save()

    pd.DataFrame(rows).to_csv(EVAL_DIR / "results.csv", index=False)
    (EVAL_DIR / "results.json").write_text(
        json.dumps({"metrics": metrics, "ablation": ablation, "results": rows}, indent=2),
        encoding="utf-8",
    )
    write_report(rows, metrics, ablation)

    print(json.dumps(metrics, indent=2))
    if ablation:
        print("\nAblation:")
        for a in ablation:
            print(f"  {a['variant']}: {a['value_pct']}%")


if __name__ == "__main__":
    main()
