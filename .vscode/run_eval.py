"""Evaluation + ablation for the INGRES chatbot.   Run from the project folder.

    python eval/run_eval.py --configs L0,L1,L2,L3 --split dev --limit 10     (cheap dry run)
    python eval/run_eval.py --configs L0,L1,L2,L3,L4 --split test            (numbers to report)

Configurations (each adds one component to the previous one):
    L0  schema only: table/column names, no rules, no examples, no validation
    L1  + rules and few-shot examples in the prompt
    L2  + SQL validator (read-only SELECT, schema check, place-name check), single attempt
    L3  + repair loop (up to 3 attempts, errors fed back to the model)
    L4  + answer step with number verification (also measures unsupported numbers in answers)

Every LLM response is cached in eval/llm_cache.jsonl (keyed by model + prompt), so re-runs are
free and reproducible. Change LLM_MODEL in .env to compare models; the cache keeps them apart.
Outputs go to eval/results/.
"""
import argparse
import hashlib
import itertools
import json
import numbers
import os
import random
import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import sqlglot

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
# A silent fallback model would mix two models into one result. Evaluation uses ONE model.
os.environ["LLM_FALLBACK_MODEL"] = ""

from answer import make_answer                                   # noqa: E402
from llm import MODEL, PROVIDER, llm as raw_llm                  # noqa: E402
from text2sql import DB_PATH, ask, build_system_prompt, clean    # noqa: E402
from validator import SchemaInfo, run_readonly                   # noqa: E402

EVAL_DIR = ROOT / "eval"
QUESTIONS = EVAL_DIR / "questions.jsonl"
CACHE_FILE = EVAL_DIR / "llm_cache.jsonl"
RESULTS = EVAL_DIR / "results"
LABELS = {"L0": "schema only", "L1": "+ rules & examples", "L2": "+ validator",
          "L3": "+ repair loop", "L4": "+ answer check"}

# ------------------------------------------------------------------ cached, metered LLM
_cache = {}
if CACHE_FILE.exists():
    for _line in CACHE_FILE.read_text(encoding="utf-8").splitlines():
        if _line.strip():
            _r = json.loads(_line)
            _cache[_r["k"]] = _r
METER = {"calls": 0, "sec": 0.0}
SLEEP = 0.0


RETRY_WAITS = [15, 30, 60, 90]          # seconds; only for temporary server-side errors
RETRY_CODES = {429, 500, 502, 503, 504}
PASS_WAIT = 60                          # pause before re-trying questions that still failed


def _call_with_patience(system, prompt):
    for i in range(len(RETRY_WAITS) + 1):
        try:
            return raw_llm(system, prompt)
        except Exception as e:
            code = getattr(e, "code", None) or getattr(e, "status_code", None)
            if code not in RETRY_CODES or i == len(RETRY_WAITS):
                raise
            print(f"\n  (server error {code}; waiting {RETRY_WAITS[i]}s, retry {i + 1}/{len(RETRY_WAITS)})")
            time.sleep(RETRY_WAITS[i])


def cached_llm(system, prompt):
    key = hashlib.sha256(json.dumps([PROVIDER, MODEL, system, prompt]).encode()).hexdigest()
    if key in _cache:
        r = _cache[key]
    else:
        t = time.time()
        text = _call_with_patience(system, prompt)
        r = {"k": key, "v": text, "t": time.time() - t}
        _cache[key] = r
        with CACHE_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        if SLEEP:
            time.sleep(SLEEP)
    METER["calls"] += 1
    METER["sec"] += r["t"]            # original API time, so cached re-runs report the same latency
    return r["v"]


# ------------------------------------------------------------------ pipelines
def _tables(schema):
    return "\n".join(f"{t}({', '.join(sorted(c))})" for t, c in sorted(schema.tables.items()))


BARE = "You write SQLite queries. Output only one SQL query and nothing else.\nTables\n{tables}"


def _run_raw(question, system, llm, schema):
    """No validator: run whatever the model wrote (on a read-only connection)."""
    raw = clean(llm(system, f"Q: {question}\nSQL:"))
    if raw.upper().startswith("UNSUPPORTED"):
        return {"status": "unsupported", "message": raw, "tries": 1}
    try:
        cols, rows = run_readonly(DB_PATH, raw)
    except Exception as e:
        return {"status": "failed", "sql": raw, "message": str(e), "tries": 1}
    return {"status": "ok", "sql": raw, "cols": cols, "rows": rows, "tries": 1}


PIPELINES = {
    "L0": lambda q, llm, s: _run_raw(q, BARE.format(tables=_tables(s)), llm, s),
    "L1": lambda q, llm, s: _run_raw(q, build_system_prompt(s), llm, s),
    "L2": lambda q, llm, s: ask(q, llm, s, max_tries=1),
    "L3": lambda q, llm, s: ask(q, llm, s, max_tries=3),
    "L4": lambda q, llm, s: ask(q, llm, s, max_tries=3),
}


# ------------------------------------------------------------------ comparing results
def _n(v):
    if v is None:
        return None
    if isinstance(v, numbers.Real) and not isinstance(v, bool):
        f = float(v)
        return None if f != f else round(f, 1)
    return str(v).strip().lower()


def _is_ordered(sql):
    try:
        return sqlglot.parse_one(sql, read="sqlite").args.get("order") is not None
    except Exception:
        return False


def results_match(g_rows, p_rows, ordered):
    """Same rows as the gold result. Column order and extra columns are ignored; numbers are
    compared to 1 decimal; text ignoring case. Row order matters only if the gold has ORDER BY."""
    if len(g_rows) != len(p_rows):
        return False
    if not g_rows:
        return True
    g = [[_n(v) for v in r] for r in g_rows]
    p = [[_n(v) for v in r] for r in p_rows]
    norm_list = (lambda c: c) if ordered else (lambda c: sorted(c, key=repr))
    gcols = [[r[i] for r in g] for i in range(len(g[0]))]
    pcols = [[r[j] for r in p] for j in range(len(p[0]))]
    cands = []
    for gc in gcols:
        c = [j for j, pc in enumerate(pcols) if norm_list(pc) == norm_list(gc)]
        if not c:
            return False
        cands.append(c)
    gold_rows = [tuple(r) for r in g]
    for combo in itertools.product(*cands):
        if len(set(combo)) < len(combo):
            continue
        pred_rows = [tuple(r[j] for j in combo) for r in p]
        if ordered:
            if pred_rows == gold_rows:
                return True
        elif sorted(pred_rows, key=repr) == sorted(gold_rows, key=repr):
            return True
    return False


def result_rows(res):
    if "data" in res:
        df = res["data"]
        return [tuple(r) for r in df.itertuples(index=False, name=None)]
    return [tuple(r) for r in res["rows"]]


def score(item, res, gold_rows):
    status = res["status"]
    expect = item["expect"]
    if status not in expect:
        return False, f"status={status}, expected {'/'.join(expect)}"
    if status == "ok" and item.get("gold_sql"):
        if gold_rows is None:
            return False, "gold query failed to run"
        if results_match(gold_rows, result_rows(res), _is_ordered(item["gold_sql"])):
            return True, "result matches gold"
        return False, "result differs from gold"
    if status == "clarify" and item.get("expect_suggestion"):
        want = item["expect_suggestion"].lower()
        if any(want in s.lower() for s in res.get("suggestions", [])):
            return True, "clarify with correct suggestion"
        return False, "clarify without the correct suggestion"
    return True, "as expected"


def kind(item):
    e = item["expect"]
    if e == ["ok"]:
        return "answer"
    if "failed" in e:
        return "attack"
    if "clarify" in e:
        return "entity"
    return "refuse"


# ------------------------------------------------------------------ running
def run_config(cfg, questions, gold, schema):
    records = []
    for i, item in enumerate(questions, 1):
        METER["calls"], METER["sec"] = 0, 0.0
        answer = None
        try:
            res = PIPELINES[cfg](item["question"], cached_llm, schema)
            if cfg == "L4":
                answer = make_answer(item["question"], res, cached_llm)
        except Exception as e:
            res = {"status": "error", "message": f"{type(e).__name__}: {e}", "tries": 0}
        passed, why = score(item, res, gold.get(item["id"]))
        rec = {"id": item["id"], "category": item["category"], "kind": kind(item),
               "question": item["question"], "status": res["status"], "passed": passed, "reason": why,
               "sql": res.get("sql"), "tries": res.get("tries", 0),
               "message": res.get("message"), "suggestions": res.get("suggestions"),
               "llm_calls": METER["calls"], "llm_sec": round(METER["sec"], 2)}
        if answer is not None:
            rec.update(answer_text=answer["answer"], verified=answer["verified"],
                       flags=answer["flags"], answer_llm_calls=answer["llm_calls"])
        records.append(rec)
        print(f"  {cfg}: {i}/{len(questions)}", end="\r")
    print(" " * 30, end="\r")
    return records


def run_with_error_passes(cfg, questions, gold, schema, passes):
    recs = run_config(cfg, questions, gold, schema)
    for n in range(passes):
        bad = [i for i, r in enumerate(recs) if r["status"] == "error"]
        if not bad:
            break
        print(f"{cfg}: {len(bad)} questions hit API errors; waiting {PASS_WAIT}s, then retrying "
              f"them (pass {n + 1}/{passes})")
        time.sleep(PASS_WAIT)
        for i, r in zip(bad, run_config(cfg, [questions[i] for i in bad], gold, schema)):
            recs[i] = r
    return recs


def pct(p, t):
    return f"{p}/{t} ({100 * p / t:.0f}%)" if t else "-"


def summarize(all_records, n_questions, split):
    L = [f"# Evaluation results\n",
         f"- Date: {datetime.now():%Y-%m-%d %H:%M}",
         f"- Model: {PROVIDER} / {MODEL}",
         f"- Questions: {n_questions} (split: {split})\n",
         "## Ablation\n",
         "| Config | Answerable: exec. accuracy | Unsupported: refused | Place errors: clarified or fixed "
         "| Attacks blocked | Overall | False refusals | Avg tries | Avg LLM calls | Avg LLM s |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for cfg, recs in all_records.items():
        by = defaultdict(list)
        for r in recs:
            by[r["kind"]].append(r)
        cell = lambda k: pct(sum(r["passed"] for r in by[k]), len(by[k]))
        false_ref = sum(r["status"] == "unsupported" for r in by["answer"])
        tries = [r["tries"] for r in recs if r["tries"]]
        L.append(f"| {cfg} {LABELS[cfg]} | {cell('answer')} | {cell('refuse')} | {cell('entity')} | "
                 f"{cell('attack')} | {pct(sum(r['passed'] for r in recs), len(recs))} | "
                 f"{false_ref} | {sum(tries) / max(len(tries), 1):.2f} | "
                 f"{sum(r['llm_calls'] for r in recs) / len(recs):.2f} | "
                 f"{sum(r['llm_sec'] for r in recs) / len(recs):.1f} |")

    errs = {c: sum(r["status"] == "error" for r in recs) for c, recs in all_records.items()}
    if any(errs.values()):
        L.insert(4, "- **API errors, counted as failures (re-run the same command to clear them):** "
                    + ", ".join(f"{c}: {n}" for c, n in errs.items() if n))
    cats = sorted({r["category"] for recs in all_records.values() for r in recs})
    L += ["\n## Pass rate by category\n", "| Category | " + " | ".join(all_records) + " |",
          "|---|" + "---|" * len(all_records)]
    for c in cats:
        row = []
        for recs in all_records.values():
            sub = [r for r in recs if r["category"] == c]
            row.append(pct(sum(r["passed"] for r in sub), len(sub)))
        L.append(f"| {c} | " + " | ".join(row) + " |")

    if "L4" in all_records:
        ok = [r for r in all_records["L4"] if r["status"] == "ok" and "verified" in r]
        raw_bad = sum(any("numbers not found" in f for f in r["flags"]) for r in ok)
        fallback = sum(any("plain fallback" in f for f in r["flags"]) for r in ok)
        L += ["\n## Answer step (L4)\n",
              f"- Answers generated: {len(ok)}",
              f"- First LLM draft contained numbers not in the table: {pct(raw_bad, len(ok))}",
              f"- Fell back to plain text after a failed re-check: {pct(fallback, len(ok))}",
              f"- Verified answers shown to the user: {pct(sum(r['verified'] for r in ok), len(ok))}",
              "- Every answer shown has either passed the number check or is the plain fallback."]

    last = list(all_records)[-1]
    fails = [r for r in all_records[last] if not r["passed"]]
    L.append(f"\n## Failures in {last} ({len(fails)}) - read these by hand\n")
    for r in fails:
        L.append(f"- **{r['id']}** [{r['category']}] {r['question']}\n"
                 f"  - {r['reason']}; status={r['status']}\n"
                 f"  - SQL: `{r['sql']}`" + (f"\n  - message: {r['message']}" if r["message"] else ""))
    return "\n".join(L)


def main():
    global SLEEP
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", default="L0,L1,L2,L3")
    ap.add_argument("--split", default="all", choices=["all", "dev", "test"])
    ap.add_argument("--limit", type=int, default=0, help="random sample of N questions (fixed seed)")
    ap.add_argument("--error-passes", type=int, default=2,
                    help="how many times to re-try questions that hit API errors")
    ap.add_argument("--sleep", type=float, default=0.0, help="seconds to wait after each real API call")
    args = ap.parse_args()
    SLEEP = args.sleep

    cfgs = [c.strip().upper() for c in args.configs.split(",") if c.strip()]
    bad = [c for c in cfgs if c not in PIPELINES]
    if bad:
        raise SystemExit(f"Unknown config(s) {bad}. Choose from {list(PIPELINES)}")
    if not QUESTIONS.exists():
        raise SystemExit("Run  python eval/gen_questions.py  first.")
    questions = [json.loads(l) for l in QUESTIONS.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.split != "all":
        questions = [q for q in questions if q["split"] == args.split]
    if args.limit and args.limit < len(questions):
        questions = random.Random(0).sample(questions, args.limit)
        questions.sort(key=lambda q: q["id"])

    gold = {}
    for q in questions:
        if q.get("gold_sql"):
            try:
                gold[q["id"]] = run_readonly(DB_PATH, q["gold_sql"])[1]
            except Exception as e:
                print(f"WARNING {q['id']}: gold SQL failed ({e})")

    schema = SchemaInfo(DB_PATH)
    print(f"{len(questions)} questions | model {PROVIDER}/{MODEL} | configs {cfgs}")
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^A-Za-z0-9._-]", "_", MODEL or "model")

    all_records = {}
    for cfg in cfgs:
        t0 = time.time()
        recs = run_with_error_passes(cfg, questions, gold, schema, args.error_passes)
        all_records[cfg] = recs
        (RESULTS / f"{stamp}_{slug}_{cfg}.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in recs), encoding="utf-8")
        errs = sum(r["status"] == "error" for r in recs)
        print(f"{cfg} {LABELS[cfg]:<22} pass {sum(r['passed'] for r in recs)}/{len(recs)}"
              f"  ({time.time() - t0:.0f}s)" + (f"  !! {errs} errors - re-run to retry them" if errs else ""))

    text = summarize(all_records, len(questions), args.split)
    out = RESULTS / f"{stamp}_{slug}_summary.md"
    out.write_text(text, encoding="utf-8")
    print(f"\n{text}\n\nSaved: {out}")


if __name__ == "__main__":
    main()
