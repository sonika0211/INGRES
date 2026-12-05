# Review-2 Presentation Notes

## 1. Implementation Highlights
- **End-to-End Hybrid Pipeline**: Combines schema-aware Text-to-SQL (`app/text2sql.py`) over 7,274 CGWB 2020 blocks (`ingres.db`) with FAISS-backed RAG (`app/rag.py`) over CGWB methodology PDFs.
- **Deterministic Safety & Validation (`app/validator.py`)**: `sqlglot` AST inspection enforces single `SELECT` queries, normalizes `LOWER()`/`LIKE`, resolves 50+ state/district aliases (`Orissa -> Odisha`, `Mysore -> Mysuru`), and raises interactive clarifications on typos or ambiguous block names.
- **Anti-Hallucination Layer (`app/answer.py`, `app/safety.py`)**: Every number in generated SQL answers is checked against the query result table; unverified outputs fall back to deterministic plain-text summaries. RAG answers require `[filename p.N]` citations and sentence-level support checks.
- **Zero-LLM State Explorer & Interactive Maps (`app/viz.py`, `app/main.py`)**: Direct SQL KPIs, category-colored Plotly charts with `ham/year` units, and block-level choropleths (`data/blocks_map.geojson`).

## 2. Screenshots to Capture for Slides
1. Chat Assistant answering a ranking question with Plotly bar chart + "How I got this" SQL expander open.
2. Misspelling clarification (`Karnatka` -> clickable `Karnataka` button).
3. RAG conceptual answer showing `[CGWB_Dynamic_GW_2025.pdf p.N]` inline citation and retrieved passages.
4. State Explorer tab showing Karnataka/Punjab KPIs, donut chart, and block choropleth map.
5. Refusal of an unsupported water-level query and blocked SQL injection attempt.

## 3. Evaluation & Ablation Tables
Run `python eval/run_eval.py --ablation` with a live API key to populate `eval/report.md` and copy the resulting numbers into your slides:
- **Benchmark**: 77 questions in `eval/questions.jsonl` (lookups, filters, aggregates, ratio-of-sums stage, rankings, comparisons, NULLs, aliases, misspellings, ambiguous blocks, follow-ups, unsupported, adversarial/injection, and 10 RAG questions).
- **Ablation Variants**:
  1. Text-to-SQL without validator
  2. Text-to-SQL with validator (1 try)
  3. Text-to-SQL with validator + retry (3 tries)
  4. Answers with vs. without the numeric verification checker

## 4. Limitations & Future Work
- **Scope**: 2020 block-level CGWB snapshot only; no historical time series, rainfall, or live depth-to-water measurements.
- **Future Work**: Multi-year CGWB integration (2017–2024), live India-WRIS API connector, and voice I/O.
