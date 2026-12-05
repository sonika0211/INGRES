# Changelog

## Phase 0 — Data, Schema, Validator & Dependency Fixes
- **Schema & Prompt Consistency**: Confirmed volume units as `ham/year` (hectare-metres per year; 43.61 million ham total national recharge = 436.15 BCM) in `schema.md`. Aligned `schema.md` and `app/text2sql.py` on computing district/state stage of extraction via `ROUND(SUM(draft_total) * 100.0 / NULLIF(SUM(net_annual_availability), 0), 1)` over assessed blocks only (`category IN ('Safe','Semi-Critical','Critical','Over-Exploited')`).
- **Database Rebuild**: Extended `ROMAN` pattern in `build_db.py` (`smart_title`) to cover `XI`–`XV` and hyphenated `-V`; rebuilt `ingres.db` (7,274 blocks, 0 unmapped states) and re-verified with `verify_data.py`.
- **Validator Extensions**: Expanded `app/validator.py` `ALIASES` to 50 DB-verified state/district alternate spellings (removed non-existent entries such as Mumbai/Bombay), added `_PREFIX_ALIASES` (`Bengaluru` -> `Bangalore Rural`/`Bangalore Urban`), and extended `LIKE`/`ILIKE` + `LOWER`/`UPPER` place-name resolution and typo detection.
- **Configuration & Dependencies**: Updated `.env.example` and `app/.env.example`; pinned all runtime, UI, RAG, evaluation, and test dependencies in `requirements.txt`.

## Phase 1 — Conversational Layer & Streamlit UI
- **Router & Follow-up Rewriter (`app/router.py`)**: Added JSON-validated intent classification (`SQL`, `RAG`, `BOTH`, `CHITCHAT`, `OUT_OF_SCOPE`) with safe SQL fallback, polite out-of-scope messaging, and a lightweight follow-up rewriter (`rewrite_followup`) that skips standalone queries to save latency.
- **Streamlit App (`app/main.py`)**: Implemented chat history (`st.chat_message` / `st.chat_input`), cached `SchemaInfo`, sidebar example buttons, rewritten-question caption, verified/unverified badges, CSV download button, clickable clarification suggestion buttons, and an expandable "How I got this" panel showing route, SQL, tries, latency, and checker flags.

## Phase 2 — Visualizations & State Explorer
- **Charts & Maps (`app/viz.py`)**: Added `auto_chart` (Plotly donut for category counts, scatter for 2+ numeric columns, horizontal/vertical bars for rankings/group-by, none for scalars; axes labelled with `ham/year`, `%`, `km²`) and `auto_map` (block-level choropleth via `data/blocks_map.geojson` joined on `block_id` capped at 250 polygons with scatter-map fallback, plus district/state aggregate point maps).
- **Safe `block_id` Injection (`app/validator.py`, `app/text2sql.py`)**: Added `inject_block_id` via `sqlglot` AST inspection when `include_block_id=True` so UI queries can render block polygons without exposing `block_id` to the LLM answer verifier.
- **State Explorer Tab (`app/main.py`)**: Added a zero-LLM "State Explorer" tab with state/UT selector, KPIs, category distribution, top Over-Exploited districts, and interactive map.

## Step A Verification & Mock LLM
- **Database & Data Quality**: Rebuilt `ingres.db` via `build_db.py` (7,274 blocks, 0 unmapped state codes) and verified with `verify_data.py` (roman-numeral title-casing `-II` confirmed).
- **Mock Provider (`app/llm.py`)**: Added `LLM_PROVIDER=mock` for offline/zero-key testing of routing, follow-up rewriting, Text-to-SQL, answer generation, and RAG.
- **Verification**: Verified all `ALIASES` targets against `ingres.db`, `LOWER()`/`LIKE` place-name resolution, ranking/category/clarify/unsupported/follow-up flows, Plotly charts (`auto_chart`), block choropleth (`auto_map`), and zero-LLM State Explorer.

## Phase 6 — Evaluation & Ablation (`eval/`)
- **Benchmark (`eval/questions.jsonl`)**: Created 77 verified questions covering lookups, filters, aggregates, ratio-of-sums district/state stage, rankings, comparisons, NULL/special categories, aliases, misspellings, ambiguous block names, multi-turn follow-ups, unsupported queries, adversarial/injection prompts, and 10 RAG questions.
- **Harness (`eval/run_eval.py`)**: Implemented `--limit N`, `--only`, `--no-cache`, `--ablation`, disk response caching (`eval/.cache.json`), order-sensitive ranking checks, RAG hit-rate/citation checks, latency mean/p95, 4-way ablation, and `eval/results.json`, `eval/results.csv`, and `eval/report.md`.

## Phase 8 — Documentation & Submission Material (`README.md`, `docs/`)
- Updated `README.md` with Mermaid architecture diagram, setup (Windows/Linux), DB/RAG build, eval, test commands, and project structure.
- Created `docs/architecture.md`, `docs/limitations.md`, `docs/DEMO.md` (5-minute 10-query script), and `docs/REVIEW2_NOTES.md`.

## Phase 3, 4 & 5 — RAG, Hallucination & Safety, and Multilingual
- **RAG (`app/rag.py`, `app/rag_build.py`)**: Built TF-IDF FAISS index over `docs/CGWB_Dynamic_GW_2025.pdf` (440 pages, 486 chunks) with relevance thresholding, `[filename p.N]` citations, and `BOTH` mode separation in `app/main.py`.
- **Hallucination & Safety (`app/safety.py`)**: Added sentence-level RAG support checking (`verify_rag_support`), entity grounding (`verify_entities`), 500-char & per-session rate limits, prompt/SQL injection blocking (`check_input_guard`), and `logs/interactions.jsonl` logging.
- **Multilingual (`app/lang.py`)**: Added Hindi, Kannada, Tamil, and Telugu detection/translation with sidebar override and post-translation digit preservation verification.

## Phase 7 — Tests & Quality (`tests/`, `ruff`)
- Added `tests/test_core.py` (offline `pytest` suite covering `build_db.smart_title`, `validator` safety/schema/aliases/fuzzy/ambiguous/row-limit, `answer` number checker & fallback, `router` JSON fallback & follow-up rewriting, `safety` guards & RAG/entity checks, `lang` detection & digit preservation, RAG threshold refusal, and mock e2e).
- Ran `ruff` and fixed lint issues across core modules and tests.
