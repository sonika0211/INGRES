# AI-Driven ChatBot for INGRES as a Virtual Assistant

An AI-driven conversational assistant for querying India's **CGWB 2020 block-level groundwater resource assessment** (INGRES) and CGWB estimation methodology documents.

## Architecture

```mermaid
flowchart LR
    U["User Input"] --> L["Language Detection & Translation"]
    L --> R["Follow-up Rewriter & Intent Router"]
    R -->|SQL| T["Schema-Aware Text-to-SQL"]
    T --> V["sqlglot Validator & Fuzzy Place Resolver"]
    V --> DB["SQLite Read-Only (ingres.db)"]
    R -->|RAG| RAG["FAISS Retriever (docs/index)"]
    R -->|BOTH| T
    R -->|BOTH| RAG
    DB --> H["Number & Entity Verification"]
    RAG --> H
    H --> O["Verified Answer, Table, Plotly Chart & Map"]
```

## Features
- **Natural Language to SQL (`app/text2sql.py`)**: Converts English (or translated) questions into safe SQLite `SELECT` queries over 7,274 blocks across India.
- **SQL & Entity Validation (`app/validator.py`)**: Enforces `SELECT`-only ASTs via `sqlglot`, resolves 50+ state/district aliases (`Bangalore -> Bangalore Urban`, `Orissa -> Odisha`), handles `LOWER()`/`LIKE` filters, detects ambiguous block names, and suggests fuzzy corrections (`rapidfuzz`).
- **RAG over CGWB Documents (`app/rag.py`, `app/rag_build.py`)**: Retrieves passages from CGWB PDFs in `docs/` using FAISS (`tfidf` or `gemini` embeddings), enforces a relevance threshold, and cites `[filename p.N]`.
- **Hallucination & Safety Guards (`app/answer.py`, `app/safety.py`)**: Verifies every number in LLM answers against the retrieved table (with plain-text fallback), checks RAG sentence support & entities, enforces a 500-character input limit and per-session rate limit, and logs interactions to `logs/interactions.jsonl`.
- **Interactive Charts & Block Maps (`app/viz.py`)**: Auto-selects Plotly bar/donut/scatter charts with `ham/year` units and renders block-level choropleth maps (`data/blocks_map.geojson`, capped at 250 polygons with scatter fallback), plus a zero-LLM **State Explorer** tab.
- **Multilingual Support (`app/lang.py`)**: Supports Hindi, Kannada, Tamil, and Telugu with automatic detection, sidebar override, and post-translation digit preservation checks.

## Setup (Windows & Linux)

1. **Clone the repository** and create a virtual environment:
   - **Windows (PowerShell)**:
     ```powershell
     python -m venv .venv
     .venv\Scripts\activate
     pip install -r requirements.txt
     ```
   - **Linux / macOS**:
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     pip install -r requirements.txt
     ```

2. **Configure environment variables**:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` to set `LLM_PROVIDER` (`gemini`, `anthropic`, or `mock` for offline testing), `LLM_MODEL`, and your API key (`GEMINI_API_KEY` or `ANTHROPIC_API_KEY`).

3. **Data & Documents**:
   - Place `AU2020.geojson` (CGWB 2020 block-level assessment) inside `data/`.
   - Place CGWB PDFs (e.g. `CGWB_Dynamic_GW_2025.pdf`, GEC-2015 methodology) inside `docs/`.

4. **Build the SQLite database & verify data**:
   ```bash
   python build_db.py
   python verify_data.py
   ```

5. **Build the RAG index**:
   ```bash
   python app/rag_build.py --provider tfidf
   # Or with Gemini embeddings (requires GEMINI_API_KEY):
   python app/rag_build.py --provider gemini
   ```

## Running the App, Evaluation & Tests

- **Launch Streamlit UI**:
  ```bash
  streamlit run app/main.py
  ```
- **Run offline with Mock LLM** (no API key required):
  ```powershell
  $env:LLM_PROVIDER="mock"
  streamlit run app/main.py
  ```
- **Run 77-question Evaluation & Ablation**:
  ```bash
  python eval/run_eval.py --ablation
  ```
- **Run Unit & Integration Tests** (no API key required):
  ```bash
  pytest -q
  ```

## Project Structure

```text
ingres-chatbot/
├── app/
│   ├── main.py          # Streamlit UI (Chat Assistant + State Explorer)
│   ├── llm.py           # Provider-agnostic LLM wrapper (gemini | anthropic | mock)
│   ├── router.py        # Follow-up rewriter & JSON intent router
│   ├── text2sql.py      # Schema-aware Text-to-SQL with retry loop
│   ├── validator.py     # sqlglot AST validator, alias/fuzzy resolver, read-only runner
│   ├── answer.py        # Answer generator + numeric verification & fallback
│   ├── rag.py           # FAISS retrieval & cited RAG answering
│   ├── rag_build.py     # CLI to build FAISS index from docs/
│   ├── viz.py           # Plotly auto-charts, block choropleths, State Explorer queries
│   ├── safety.py        # Input/rate limits, RAG/entity checks, interaction logging
│   └── lang.py          # Language detection & translation with digit preservation
├── data/                # AU2020.geojson & blocks_map.geojson
├── docs/                # CGWB PDFs, architecture, limitations, demo & Review-2 notes
├── eval/                # 77-question benchmark (questions.jsonl) & run_eval.py
├── tests/               # Offline pytest suite
├── build_db.py          # GeoJSON -> ingres.db + blocks_map.geojson
├── verify_data.py       # Data quality checks
├── schema.md            # Final SQLite schema & query rules
├── requirements.txt     # Pinned dependencies (UI, RAG, eval, tests, FastAPI)
└── requirements-web.txt # Minimal dependencies for the optional FastAPI web backend (`app/api.py`)
```

## Limitations & Future Work
- **2020 Snapshot Only**: `ingres.db` contains only the 2020 block-level CGWB assessment. Historical multi-year trends and live groundwater depth (water-level) time series are not available. See [docs/limitations.md](docs/limitations.md).
- **Future Work**: Integrating India-WRIS live water-level APIs, multi-year CGWB assessments (2017/2022/2023/2024), and voice input/output.
