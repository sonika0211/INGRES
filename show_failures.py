"""Show the bot's SQL next to the gold SQL (with results) for every failed question.
Run from the project folder after run_eval.py:
    python show_failures.py
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))
from text2sql import DB_PATH          # noqa: E402
from validator import run_readonly    # noqa: E402

res = pd.read_csv("eval_results.csv", dtype=str, keep_default_na=False)
qs = pd.read_csv("questions.csv", dtype=str, keep_default_na=False).set_index("id")


def run(sql):
    try:
        cols, rows = run_readonly(DB_PATH, sql, timeout_s=30)
        return pd.DataFrame(rows, columns=cols)
    except Exception as e:
        return f"ERROR: {e}"


def show(df):
    print(df.head(8).to_string(index=False) if isinstance(df, pd.DataFrame) else df)


print(f"eval_results.csv has {len(res)} rows. Verdicts: {res.verdict.value_counts().to_dict()}")
failed = res[res.verdict.isin(["FAIL", "ERROR"])]
if failed.empty:
    print("No FAIL/ERROR rows in this file. If you expected failures, eval_results.csv was probably overwritten by a "
          "later partial run (--only / --category). Re-run:  python run_eval.py --no-answer --pause 6")
for _, r in failed.iterrows():
    print("=" * 100)
    print(r["id"], "|", r["question"], "|", r["reason"])
    print("\nBOT SQL :", r["sql"] or "(none)")
    if r["sql"]:
        show(run(r["sql"]))
    gold = qs.loc[r["id"], "gold_sql"]
    if gold:
        print("\nGOLD SQL:", gold)
        show(run(gold))
