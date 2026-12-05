from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pathlib import Path
import json
import re
import sqlite3

try:
    from .text2sql import ask
    from .answer import make_answer
    from .llm import llm
    from .validator import SchemaInfo
except ImportError:
    from text2sql import ask
    from answer import make_answer
    from llm import llm
    from validator import SchemaInfo

BASE = Path(__file__).resolve().parent.parent
DB = BASE / "ingres.db"
GEOJSON = BASE / "data" / "blocks_map.geojson"

app = FastAPI(title="INGRES API", version="1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def db_available():
    return DB.exists()


def query_db(sql, params=()):
    if not db_available():
        raise HTTPException(status_code=503, detail="ingres.db is not generated")
    con = sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True)   # read-only
    con.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in con.execute(sql, params)]
    finally:
        con.close()


@app.get("/api/health")
def health():
    return {"database": db_available(), "geojson": GEOJSON.exists()}


@app.get("/api/stats")
def stats():
    totals = query_db("""
        SELECT COUNT(*) AS total_blocks,
               SUM(category='Safe') AS safe,
               SUM(category='Semi-Critical') AS semi_critical,
               SUM(category='Critical') AS critical,
               SUM(category='Over-Exploited') AS over_exploited,
               SUM(category='Not Assessed' OR category='Saline') AS unassessed
        FROM blocks
    """)[0]
    return totals


@app.get("/api/states")
def states():
    return query_db("""
        SELECT state_name, COUNT(*) AS blocks,
               SUM(category='Safe') AS safe,
               SUM(category='Semi-Critical') AS semi_critical,
               SUM(category='Critical') AS critical,
               SUM(category='Over-Exploited') AS over_exploited
        FROM blocks
        WHERE state_name IS NOT NULL
        GROUP BY state_name
        ORDER BY state_name
    """)


@app.get("/api/blocks")
def blocks(state: str | None = None, district: str | None = None,
           category: str | None = None, limit: int = 500):
    clauses, params = [], []
    if state:
        clauses.append("LOWER(state_name)=LOWER(?)")
        params.append(state)
    if district:
        clauses.append("LOWER(district)=LOWER(?)")
        params.append(district)
    if category and category.lower() != "all":
        clauses.append("category=?")
        params.append(category)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(min(max(limit, 1), 2000))
    return query_db(f"""
        SELECT block_id, block, district, state_name, state_code, category,
               net_annual_availability, draft_irrigation,
               draft_domestic_industrial, draft_total, stage_pct,
               lat, lon, area_km2, year
        FROM blocks{where}
        LIMIT ?
    """, params)


@app.get("/api/geojson")
def geojson():
    if not GEOJSON.exists():
        raise HTTPException(status_code=404, detail="blocks_map.geojson has not been generated")
    return FileResponse(GEOJSON, media_type="application/geo+json")


STATE_NAMES = sorted([
    "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh",
    "Chhattisgarh", "Dadra and Nagar Haveli", "Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep",
    "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry",
    "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand",
    "West Bengal"], key=len, reverse=True)

# order matters: check the longer / more specific labels first
CATEGORY_PATTERNS = [
    ("Over-Exploited", re.compile(r"\bover[\s-]?exploited\b", re.I)),
    ("Semi-Critical", re.compile(r"\bsemi[\s-]?critical\b", re.I)),
    ("Not Assessed", re.compile(r"\bnot[\s-]assessed\b", re.I)),
    ("Critical", re.compile(r"\bcritical\b", re.I)),
    ("Saline", re.compile(r"\bsaline\b", re.I)),
    ("Safe", re.compile(r"\bsafe\b", re.I)),
]
MAP_ROWS = 200       # result rows used to find blocks for the map
MAX_MAP_IDS = 3000

_schema = None


def get_schema():
    """Read the table/column/place-name lists once, not on every request."""
    global _schema
    if _schema is None:
        _schema = SchemaInfo(DB)
    return _schema


def detect_state(question, table):
    if table is not None and "state_name" in table.columns:
        names = table["state_name"].dropna().unique()
        if len(names) == 1:
            return str(names[0])
    for name in STATE_NAMES:
        if re.search(r"\b" + re.escape(name) + r"\b", question, re.I):
            return name
    return None


def detect_category(question, fallback=None):
    for label, rx in CATEGORY_PATTERNS:
        if rx.search(question):
            return label
    return fallback


def block_ids_for(table, state):
    """block_id values for the rows of the result, so the map can highlight them.
    The bot's SQL rarely selects block_id, so look the blocks up by name."""
    if table is None or table.empty:
        return []
    cols = set(table.columns)
    t = table.head(MAP_ROWS)
    if "block_id" in cols:
        return [int(x) for x in t["block_id"].dropna()]
    ids = []
    if {"district", "block"} <= cols:
        for _, r in t.iterrows():
            sql, params = "SELECT block_id FROM blocks WHERE block = ? AND district = ?", [r["block"], r["district"]]
            st = r["state_name"] if "state_name" in cols else state
            if st:
                sql += " AND LOWER(state_name) = LOWER(?)"
                params.append(st)
            ids += [x["block_id"] for x in query_db(sql, params)]
    elif "district" in cols:
        for d in t["district"].dropna().unique():
            sql, params = "SELECT block_id FROM blocks WHERE district = ?", [d]
            if state:
                sql += " AND LOWER(state_name) = LOWER(?)"
                params.append(state)
            ids += [x["block_id"] for x in query_db(sql, params)]
    elif "state_name" in cols:
        states = [s for s in t["state_name"].dropna().unique()]
        if states:
            marks = ",".join("?" * len(states))
            ids += [x["block_id"] for x in query_db(f"SELECT block_id FROM blocks WHERE state_name IN ({marks})", states)]
    return list(dict.fromkeys(ids))[:MAX_MAP_IDS]


@app.post("/api/chat")
def chat(payload: dict):
    question = str(payload.get("question", "")).strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question is required")
    if not db_available():
        raise HTTPException(status_code=503, detail="ingres.db is not generated")

    try:
        result = ask(question, llm, get_schema())
        answer = make_answer(question, result, llm)
    except Exception as e:      # e.g. the language model is rate-limited or down
        raise HTTPException(
            status_code=503,
            detail=f"The language model is unavailable right now ({type(e).__name__}). Please try again in a minute.")

    table = answer["table"]
    total_rows = 0 if table is None else len(table)
    # to_json turns NaN into null, so the response is valid JSON even when values are missing
    records = [] if table is None else json.loads(table.head(30).to_json(orient="records"))

    state = detect_state(question, table)
    category = detect_category(question, payload.get("category"))

    return {
        "answer": answer["answer"],
        "verified": answer["verified"],
        "flags": answer["flags"],
        "table": records,
        "total_rows": total_rows,
        "sql": answer["sql"],
        "location": {"state": state, "district": None, "block": None,
                     "administrative_level": "state" if state else "india",
                     "category_filter": category, "assessment_year": 2020},
        "relevant_block_ids": block_ids_for(table, state),
    }
