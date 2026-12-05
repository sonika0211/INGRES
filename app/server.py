import logging
import math
import numbers
import time
from contextlib import asynccontextmanager
from datetime import date, datetime

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from answer import make_answer
from llm import MODEL, llm
from text2sql import DB_PATH, ask
from validator import SchemaInfo

logger = logging.getLogger(__name__)
MODEL_BUSY_CODES = {429, 500, 502, 503, 504}
MAX_RESPONSE_ROWS = 200


class AskRequest(BaseModel):
    question: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.schema = SchemaInfo(DB_PATH)
    yield


app = FastAPI(title="INGRES Chat API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _is_model_busy(error):
    for attribute in ("code", "status_code"):
        value = getattr(error, attribute, None)
        try:
            if int(value) in MODEL_BUSY_CODES:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _plain_value(value):
    if value is None:
        return None
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, numbers.Real) and not isinstance(value, bool):
        numeric = float(value)
        return None if not math.isfinite(numeric) else value
    try:
        missing = pd.isna(value)
        if isinstance(missing, (bool, np.bool_)) and missing:
            return None
    except (TypeError, ValueError):
        pass
    return value


def _response_rows(table):
    if table is None:
        return [], [], 0
    columns = [str(column) for column in table.columns]
    total_rows = len(table)
    rows = [
        [_plain_value(value) for value in row]
        for row in table.head(MAX_RESPONSE_ROWS).itertuples(index=False, name=None)
    ]
    return columns, rows, total_rows


def _pipeline(question, schema):
    model_errors = []

    def tracked_llm(system, prompt):
        try:
            return llm(system, prompt)
        except Exception as error:
            model_errors.append(error)
            raise

    result = ask(question, tracked_llm, schema)
    answer = make_answer(question, result, tracked_llm)
    if model_errors:
        raise model_errors[0]
    return result, answer


@app.get("/api/health")
def health():
    return {"ok": True, "model": MODEL}


@app.post("/api/ask")
def ask_question(payload: AskRequest, request: Request):
    question = payload.question
    if not question.strip() or len(question) > 300:
        raise HTTPException(status_code=400, detail="Question must contain 1 to 300 characters.")

    started = time.perf_counter()
    try:
        result, answer = _pipeline(question, request.app.state.schema)
        status = result.get("status", "failed")
        table = answer.get("table")
        columns, rows, total_rows = _response_rows(table)
        raw_tries = result.get("tries")
        if raw_tries is None:
            attempts = result.get("attempts")
            raw_tries = len(attempts) if isinstance(attempts, list) else 1

        flags = answer.get("flags", [])
        if status == "failed":
            flags = ["Query generation or validation failed."]

        return {
            "status": status,
            "answer": str(answer.get("answer", "")),
            "verified": bool(answer.get("verified", False)),
            "flags": [str(flag) for flag in flags],
            "sql": answer.get("sql"),
            "columns": columns,
            "rows": rows,
            "total_rows": total_rows,
            "truncated": total_rows >= MAX_RESPONSE_ROWS,
            "suggestions": [str(item) for item in result.get("suggestions", [])],
            "tries": int(raw_tries),
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }
    except HTTPException:
        raise
    except Exception as error:
        if _is_model_busy(error):
            logger.warning("Model provider is busy while processing a question.", exc_info=True)
            return JSONResponse(status_code=503, content={"error": "model_busy"})
        logger.exception("Unexpected error while processing a question.")
        return JSONResponse(status_code=500, content={"error": "internal"})
