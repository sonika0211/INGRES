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
