import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import server


@pytest.fixture(scope="module")
def client():
    with TestClient(server.app) as test_client:
        yield test_client


def use_fake_llm(monkeypatch, sql):
    def fake_llm(system, prompt):
        if prompt.startswith("Q:"):
            return sql
        return "The matching query result is shown in the table."

    monkeypatch.setattr(server, "llm", fake_llm)


def test_ok_returns_query_result(client, monkeypatch):
    use_fake_llm(
        monkeypatch,
        "SELECT COUNT(*) AS block_count FROM blocks WHERE state_name = 'Karnataka'",
    )

    response = client.post("/api/ask", json={"question": "How many blocks are in Karnataka?"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["verified"] is True
    assert body["sql"]
    assert body["columns"] == ["block_count"]
    assert body["rows"][0][0] > 0
    assert body["total_rows"] == 1
    assert body["truncated"] is False
    assert body["elapsed_ms"] >= 0


def test_clarify_returns_place_suggestions(client, monkeypatch):
    use_fake_llm(
        monkeypatch,
        "SELECT block FROM blocks WHERE district = 'Kolaar' AND category = 'Critical'",
    )

    response = client.post("/api/ask", json={"question": "Which blocks in Kolaar are Critical?"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "clarify"
    assert body["suggestions"]
    assert any("Kolar" in suggestion for suggestion in body["suggestions"])
    assert body["rows"] == []


def test_unsupported_question_returns_pipeline_answer(client, monkeypatch):
    use_fake_llm(monkeypatch, "UNSUPPORTED: this assessment has no water-level measurements")

    response = client.post("/api/ask", json={"question": "What is the water level in Jaipur?"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "unsupported"
    assert body["answer"]
    assert body["rows"] == []


@pytest.mark.parametrize("question", ["", "   "])
def test_empty_question_is_rejected(client, question):
    response = client.post("/api/ask", json={"question": question})

    assert response.status_code == 400


def test_question_over_300_characters_is_rejected(client):
    response = client.post("/api/ask", json={"question": "x" * 301})

    assert response.status_code == 400


def test_busy_model_error_returns_safe_503(client, monkeypatch):
    class BusyError(Exception):
        code = 503

    def busy_llm(system, prompt):
        raise BusyError("provider details must not be exposed")

    monkeypatch.setattr(server, "llm", busy_llm)

    response = client.post("/api/ask", json={"question": "How many blocks are in Karnataka?"})

    assert response.status_code == 503
    assert response.json() == {"error": "model_busy"}
    assert "provider details" not in response.text


def test_nan_result_is_serialized_as_json_null(client, monkeypatch):
    use_fake_llm(monkeypatch, "SELECT block FROM blocks LIMIT 1")
    make_answer = server.make_answer

    def answer_with_nan(question, result, llm):
        answer = make_answer(question, result, llm)
        answer["table"] = pd.DataFrame({"measurement": [np.nan]})
        return answer

    monkeypatch.setattr(server, "make_answer", answer_with_nan)
    response = client.post("/api/ask", json={"question": "Show one block."})

    assert response.status_code == 200
    assert response.json()["columns"] == ["measurement"]
    assert response.json()["rows"] == [[None]]
