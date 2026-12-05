# System Architecture

This document maps the Review-1 conceptual pipeline to the implemented modules in `app/`.

## Pipeline Mapping

```mermaid
flowchart TD
    A["1. User Input (app/main.py, app/safety.py)"] --> B["2. Language Handling (app/lang.py)"]
    B --> C["3. Follow-up Rewriter & Intent Router (app/router.py)"]
    C -->|SQL / BOTH| D["4. Schema-Aware Text-to-SQL (app/text2sql.py)"]
    D --> E["5. AST & Entity Validation (app/validator.py)"]
    E --> F["6. Read-Only Data Retrieval (ingres.db)"]
    C -->|RAG / BOTH| G["7. FAISS Document Retrieval (app/rag.py)"]
    F --> H["8. Hallucination & Safety Checks (app/answer.py, app/safety.py)"]
    G --> H
    H --> I["9. Response Generation (app/answer.py, app/rag.py)"]
    I --> J["10. Output: Verified Text, Table, Plotly Chart/Map & Translation (app/viz.py, app/main.py)"]
```

## Module Responsibilities

| Stage | Module | Key Functions / Classes | Purpose |
|---|---|---|---|
| **User Input & Guardrails** | `app/main.py`, `app/safety.py` | `check_input_guard`, `log_interaction` | Enforces 500-char input cap, per-session rate limit, and logs all turns to `logs/interactions.jsonl`. |
| **Language Handling** | `app/lang.py` | `detect_language`, `translate_to_english`, `translate_from_english` | Detects Hindi/Kannada/Tamil/Telugu (with sidebar override) and preserves digits across translation. |
| **Intent Router** | `app/router.py` | `rewrite_followup`, `route_question` | Rewrites elliptic follow-ups and classifies into `SQL`, `RAG`, `BOTH`, `CHITCHAT`, or `OUT_OF_SCOPE` (strict JSON with `SQL` fallback). |
| **Text-to-SQL** | `app/text2sql.py` | `ask`, `build_system_prompt` | Generates SQLite `SELECT` queries using `SchemaInfo`, rules, and few-shot examples with up to 3 validation-guided retries. |
| **Validation & Resolution** | `app/validator.py` | `validate`, `SchemaInfo`, `inject_block_id`, `run_readonly` | Enforces single `SELECT`, table/column checks, `LOWER`/`LIKE` normalization, 50+ `ALIASES`, fuzzy suggestions (`rapidfuzz`), ambiguous block checks, and `LIMIT 200`. |
| **RAG Retrieval** | `app/rag.py`, `app/rag_build.py` | `build_index`, `retrieve`, `answer_rag` | Extracts PDFs via `pypdf`, chunks with overlap, indexes with FAISS (`tfidf` or `gemini`), filters by relevance score, and cites `[filename p.N]`. |
| **Hallucination Detection** | `app/answer.py`, `app/safety.py` | `unsupported_numbers`, `verify_rag_support`, `verify_entities` | Verifies every number in SQL answers against the DataFrame (falling back to deterministic plain text if unverified), and checks RAG sentence/entity grounding. |
| **Visualizations & Explorer** | `app/viz.py` | `auto_chart`, `auto_map`, `explorer_state_data` | Builds Plotly bar/donut/scatter charts with `ham/year` units, block choropleths (`blocks_map.geojson`, capped at 250 polygons), and zero-LLM State Explorer dashboards. |
| **LLM Abstraction** | `app/llm.py` | `llm` | Unified interface supporting `gemini`, `anthropic`, and `mock` providers via `.env`. |
