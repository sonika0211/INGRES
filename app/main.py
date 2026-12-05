"""Streamlit conversational UI for the INGRES Virtual Assistant."""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from rapidfuzz import fuzz

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from answer import SOURCE, make_answer  # noqa: E402
from lang import (  # noqa: E402
    SUPPORTED_LANGUAGES,
    detect_language,
    translate_from_english,
    translate_to_english,
)
from llm import MODEL, PROVIDER, llm  # noqa: E402
from rag import answer_rag  # noqa: E402
from router import (  # noqa: E402
    CHITCHAT_HELP,
    OUT_OF_SCOPE_EXPLANATION,
    rewrite_followup,
    route_question,
)
from safety import check_input_guard, log_interaction, verify_entities  # noqa: E402
from text2sql import DB_PATH, ask  # noqa: E402
from validator import SchemaInfo  # noqa: E402
from viz import auto_chart, auto_map, explorer_state_data, explorer_states  # noqa: E402

GEOJSON_PATH = ROOT_DIR / "data" / "blocks_map.geojson"

EXAMPLE_QUESTIONS = [
    ("State ranking", "Which 5 states have the most Over-Exploited blocks?"),
    ("Category counts", "How many blocks are in each category in Tamil Nadu?"),
    ("District comparison", "Top 5 districts in Punjab by average stage of extraction"),
    ("Block lookup", "What is the stage of extraction of Anekal block in Karnataka?"),
    ("Methodology (RAG)", "What does Over-Exploited mean under GEC-2015 methodology?"),
    ("Unsupported", "What is the groundwater level in Pune?"),
]


@st.cache_resource
def get_schema() -> SchemaInfo:
    """Load database schema and valid place names once per app process."""
    return SchemaInfo(DB_PATH)


def _apply_suggestion(question: str, suggestion: str) -> str:
    """Substitute a user-selected clarification suggestion into the question."""
    # Handle ambiguous block suggestions formatted like "Reserved Forest (Vellore, Tamil Nadu)"
    m = re.match(r"^(.+?)\s*\(([^,]+),\s*([^)]+)\)$", suggestion.strip())
    if m:
        block, district, state = m.groups()
        return f"{question} (specifically block {block} in {district} district, {state})"

    # Otherwise find the closest word/phrase in the question and replace it
    best_span, best_score = None, 0.0
    for token in question.split():
        cleaned = re.sub(r"[^A-Za-z0-9-]", "", token)
        if len(cleaned) < 3:
            continue
        score = fuzz.WRatio(cleaned.lower(), suggestion.lower())
        if score > best_score:
            best_score = score
            best_span = cleaned
    if best_span and best_score >= 55:
        return re.sub(rf"\b{re.escape(best_span)}\b", suggestion, question, count=1)
    # Handle known spelling switches like Bengaluru -> Bangalore Rural
    if re.search(r"\bbengaluru\b|\bbangalore\b", question, re.IGNORECASE):
        return re.sub(r"\b(?:bengaluru|bangalore)\b", suggestion, question, count=1, flags=re.IGNORECASE)
    return f"{question} ({suggestion})"


def _run_pipeline(
    user_question: str,
    history: list[dict[str, Any]],
    lang_override: str = "auto",
) -> dict[str, Any]:
    """Run language -> rewrite -> intent route -> SQL/RAG -> safety -> answer payload."""
    schema = get_schema()
    started = time.perf_counter()

    detected_lang = detect_language(user_question) if lang_override == "auto" else lang_override
    en_question = translate_to_english(user_question, detected_lang, llm) if detected_lang != "en" else user_question

    rewritten, was_rewritten = rewrite_followup(en_question, history, llm)
    route = route_question(rewritten, llm)
    intent = route["intent"]

    payload: dict[str, Any] = {
        "role": "assistant",
        "original_question": user_question,
        "rewritten_question": rewritten if was_rewritten else (en_question if detected_lang != "en" else None),
        "language": detected_lang,
        "intent": intent,
        "route_reason": route.get("reason", ""),
        "status": "ok",
        "answer": "",
        "verified": True,
        "flags": [],
        "sql": None,
        "tries": 0,
        "table": None,
        "suggestions": [],
        "source": SOURCE,
        "latency_s": 0.0,
    }

    if intent == "CHITCHAT":
        payload["answer"] = CHITCHAT_HELP
    elif intent == "OUT_OF_SCOPE":
        payload["status"] = "unsupported"
        payload["answer"] = OUT_OF_SCOPE_EXPLANATION
    elif intent == "RAG":
        try:
            rag_res = answer_rag(rewritten, llm)
            payload["answer"] = rag_res["answer"]
            payload["verified"] = rag_res["verified"]
            payload["flags"] = list(rag_res.get("flags", []))
            payload["rag_chunks"] = rag_res.get("chunks", [])
            payload["rag_citations"] = rag_res.get("citations", [])
            if not rag_res.get("chunks"):
                payload["status"] = "unsupported"
                payload["source"] = "Source: CGWB reference documents in docs/."
            else:
                srcs = ", ".join(dict.fromkeys(c["source"] for c in rag_res["chunks"]))
                payload["source"] = f"Source: CGWB documents ({srcs})."
        except FileNotFoundError as exc:
            payload["status"] = "failed"
            payload["verified"] = False
            payload["answer"] = f"Document index not built yet. Run `python app/rag_build.py`. ({exc})"
    else:
        # SQL or BOTH
        sql_res = ask(rewritten, llm, schema, include_block_id=True)
        raw_table = sql_res.get("data")
        if isinstance(raw_table, pd.DataFrame) and "block_id" in raw_table.columns:
            display_res = {**sql_res, "data": raw_table.drop(columns=["block_id"])}
        else:
            display_res = sql_res
        ans_res = make_answer(rewritten, display_res, llm)
        payload["status"] = sql_res.get("status", "failed")
        payload["sql"] = ans_res.get("sql")
        payload["tries"] = sql_res.get("tries", len(sql_res.get("attempts", [])) or 0)
        payload["table"] = ans_res.get("table")
        payload["map_table"] = raw_table
        payload["verified"] = bool(ans_res.get("verified", False))
        payload["flags"] = list(ans_res.get("flags", []))
        payload["suggestions"] = list(sql_res.get("suggestions", []))

        text = str(ans_res.get("answer", ""))
        if SOURCE in text:
            head, tail = text.split(SOURCE, 1)
            sql_text = head.strip()
            payload["source"] = (SOURCE + tail).strip()
        else:
            sql_text = text.strip()

        if intent == "BOTH":
            try:
                rag_res = answer_rag(rewritten, llm)
                payload["rag_chunks"] = rag_res.get("chunks", [])
                payload["rag_citations"] = rag_res.get("citations", [])
                payload["flags"].extend(rag_res.get("flags", []))
                payload["verified"] = payload["verified"] and bool(rag_res.get("verified", True))
                payload["answer"] = (
                    f"**2020 Assessment Data (SQL)**\n\n{sql_text}\n\n"
                    f"**CGWB Methodology & Document Context (RAG)**\n\n{rag_res['answer']}"
                )
                if rag_res.get("chunks"):
                    srcs = ", ".join(dict.fromkeys(c["source"] for c in rag_res["chunks"]))
                    payload["source"] = f"{payload['source']} | Docs: {srcs}"
            except FileNotFoundError:
                payload["answer"] = sql_text
                payload["flags"].append("RAG index missing; showed SQL result only")
        else:
            payload["answer"] = sql_text

    # Entity check on grounded outputs (SQL / RAG / BOTH)
    if payload["status"] == "ok" and payload["answer"]:
        known_states = set(schema.names.get("state_name", {}).values())
        ent_ok, ent_flags = verify_entities(
            payload["answer"],
            table=payload.get("table"),
            chunks=payload.get("rag_chunks"),
            known_states=known_states,
            question=rewritten,
        )
        if not ent_ok:
            payload["verified"] = False
            payload["flags"].extend(ent_flags)

    # Translate verified English answer back if user language != English
    if detected_lang != "en" and payload["answer"]:
        tr_text, digits_ok, tr_flags = translate_from_english(payload["answer"], detected_lang, llm)
        payload["answer"] = tr_text
        if not digits_ok:
            payload["flags"].extend(tr_flags)

    payload["latency_s"] = round(time.perf_counter() - started, 2)
    try:
        log_interaction(
            question=user_question,
            route=intent,
            sql=payload.get("sql"),
            tries=payload.get("tries", 0),
            verified=payload["verified"],
            flags=payload["flags"],
            latency_s=payload["latency_s"],
        )
    except Exception:
        pass
    return payload


def _render_assistant_message(msg: dict[str, Any], msg_idx: int) -> None:
    """Render an assistant response with badge, table, clarify buttons, and SQL details."""
    if msg.get("rewritten_question"):
        st.caption(f"Interpreted as: *{msg['rewritten_question']}*")

    st.markdown(msg.get("answer", ""))

    # Verification badge
    status = msg.get("status", "ok")
    if status == "ok":
        if msg.get("verified"):
            st.success("Verified against 2020 CGWB database", icon="✅")
        else:
            st.warning("Unverified / fallback answer shown — check table below", icon="⚠️")
    elif status == "clarify":
        st.info("Clarification needed — pick one of the matches below:", icon="❓")
        suggestions = msg.get("suggestions") or []
        if suggestions:
            cols = st.columns(min(len(suggestions), 3))
            for i, s in enumerate(suggestions):
                with cols[i % len(cols)]:
                    if st.button(s, key=f"clarify_{msg_idx}_{i}", use_container_width=True):
                        st.session_state["pending_question"] = _apply_suggestion(
                            msg.get("original_question", ""), s
                        )
                        st.rerun()
    elif status == "unsupported":
        st.info("Out of scope for the 2020 block assessment dataset", icon="ℹ️")
    elif status == "failed":
        st.error("Query generation failed — try rephrasing your question", icon="⚠️")

    # Data table + CSV download
    table: pd.DataFrame | None = msg.get("table")
    map_table: pd.DataFrame | None = msg.get("map_table")
    if map_table is None:
        map_table = table
    if isinstance(table, pd.DataFrame):
        if table.empty and status == "ok":
            st.info("No matching rows were returned for this query.")
        elif not table.empty:
            chart_fig = auto_chart(table)
            map_fig = auto_map(map_table, DB_PATH, GEOJSON_PATH)
            if chart_fig is not None and map_fig is not None:
                c1, c2 = st.columns(2)
                with c1:
                    st.plotly_chart(chart_fig, use_container_width=True, key=f"chart_{msg_idx}")
                with c2:
                    st.plotly_chart(map_fig, use_container_width=True, key=f"map_{msg_idx}")
            elif chart_fig is not None:
                st.plotly_chart(chart_fig, use_container_width=True, key=f"chart_{msg_idx}")
            elif map_fig is not None:
                st.plotly_chart(map_fig, use_container_width=True, key=f"map_{msg_idx}")

            st.dataframe(table, use_container_width=True, hide_index=True)
            csv_bytes = table.to_csv(index=False).encode("utf-8")
            st.download_button(
                label="Download CSV",
                data=csv_bytes,
                file_name=f"ingres_result_{msg_idx}.csv",
                mime="text/csv",
                key=f"dl_{msg_idx}",
            )

    # Expandable transparency panel
    with st.expander("How I got this"):
        st.write(f"**Intent route:** `{msg.get('intent', 'SQL')}` ({msg.get('route_reason', '')})")
        if msg.get("sql"):
            st.code(msg["sql"], language="sql")
        st.write(
            f"**SQL tries:** {msg.get('tries', 0)} · "
            f"**Verified:** {msg.get('verified', False)} · "
            f"**Latency:** {msg.get('latency_s', 0)}s"
        )
        if msg.get("flags"):
            st.write("**Checker flags:**", ", ".join(str(f) for f in msg["flags"]))
        if msg.get("rag_chunks"):
            st.write("**Retrieved passages:**")
            for ch in msg["rag_chunks"]:
                st.caption(f"[{ch['source']} p.{ch['page']}] (score={ch['score']}): {ch['text'][:240]}...")

    if msg.get("source"):
        st.caption(msg["source"])


def _render_explorer_tab() -> None:
    """Render the zero-LLM State Explorer tab (KPIs, charts, districts, map)."""
    st.subheader("State Explorer (2020 CGWB Assessment · Direct SQL, No LLM)")
    states = ["All India"] + explorer_states(DB_PATH)
    default_idx = states.index("Karnataka") if "Karnataka" in states else 0
    selected = st.selectbox("Select State / UT", states, index=default_idx, key="explorer_state")

    data = explorer_state_data(DB_PATH, selected)
    kpi_row = data["kpis"].iloc[0]

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Total Blocks", f"{int(kpi_row['total_blocks'] or 0):,}")
    m2.metric("Safe", f"{int(kpi_row['safe_blocks'] or 0):,}")
    m3.metric("Semi-Critical", f"{int(kpi_row['semi_critical_blocks'] or 0):,}")
    m4.metric("Critical", f"{int(kpi_row['critical_blocks'] or 0):,}")
    m5.metric("Over-Exploited", f"{int(kpi_row['over_exploited_blocks'] or 0):,}")
    stage_val = kpi_row["stage_pct"]
    m6.metric("Overall Stage", f"{stage_val:.1f}%" if pd.notna(stage_val) else "N/A")

    c1, c2 = st.columns(2)
    with c1:
        cat_fig = auto_chart(data["categories"])
        if cat_fig is not None:
            st.plotly_chart(cat_fig, use_container_width=True, key="explorer_cat_chart")
    with c2:
        oe_df = data["oe_districts"]
        if oe_df.empty:
            st.info(f"No Over-Exploited blocks reported in {selected}.")
        else:
            plot_oe = oe_df[["district", "over_exploited_blocks"]].head(12)
            oe_fig = auto_chart(plot_oe)
            if oe_fig is not None:
                oe_fig.update_layout(title=f"Top Over-Exploited Districts in {selected}")
                st.plotly_chart(oe_fig, use_container_width=True, key="explorer_oe_chart")

    map_fig = auto_map(data["blocks"], DB_PATH, GEOJSON_PATH)
    if map_fig is not None:
        st.plotly_chart(map_fig, use_container_width=True, key="explorer_map")

    if not oe_df.empty:
        with st.expander("Top Over-Exploited Districts (table)"):
            st.dataframe(oe_df, use_container_width=True, hide_index=True)


def main() -> None:
    st.set_page_config(
        page_title="INGRES Groundwater Virtual Assistant",
        page_icon="💧",
        layout="wide",
    )

    if "messages" not in st.session_state:
        st.session_state["messages"] = []
    if "pending_question" not in st.session_state:
        st.session_state["pending_question"] = None

    with st.sidebar:
        st.title("INGRES Assistant")
        st.caption(
            "AI-Driven Virtual Assistant for India's **2020 CGWB** block-level "
            "groundwater resource assessment (7,274 blocks)."
        )
        st.divider()
        st.subheader("Example questions")
        for label, q_text in EXAMPLE_QUESTIONS:
            if st.button(f"{label}: {q_text}", key=f"ex_{label}", use_container_width=True):
                st.session_state["pending_question"] = q_text
                st.rerun()
        st.divider()
        lang_options = ["auto"] + list(SUPPORTED_LANGUAGES.keys())
        lang_labels = {"auto": "Auto-detect", **SUPPORTED_LANGUAGES}
        st.selectbox(
            "Language",
            options=lang_options,
            format_func=lambda c: lang_labels.get(c, c),
            key="lang_override",
        )
        if st.button("Clear conversation", use_container_width=True):
            st.session_state["messages"] = []
            st.session_state["pending_question"] = None
            st.rerun()
        st.divider()
        st.caption(f"Provider: `{PROVIDER}` · Model: `{MODEL or 'unset'}`")
        st.caption(
            "**Data scope:** 2020 assessment only (volumes in `ham/year`). "
            "No historical trends, live water levels, or rainfall."
        )

    st.header("INGRES Groundwater Virtual Assistant")
    st.caption(
        "Ask questions about India's 2020 block-level groundwater assessment "
        "(recharge, draft, stage of extraction, and categories)."
    )

    # Check DB availability up front without crashing
    if not Path(DB_PATH).exists():
        st.error("Database `ingres.db` not found. Run `python build_db.py` first.")
        return

    chat_tab, explorer_tab = st.tabs(["Chat Assistant", "State Explorer"])

    with explorer_tab:
        _render_explorer_tab()

    with chat_tab:
        for idx, msg in enumerate(st.session_state["messages"]):
            with st.chat_message(msg["role"]):
                if msg["role"] == "user":
                    st.markdown(msg["content"])
                else:
                    _render_assistant_message(msg, idx)

        user_input = st.chat_input("Ask a question about India's 2020 groundwater data...")
        queued = st.session_state.pop("pending_question", None)
        prompt = queued or user_input

        if prompt:
            prompt = prompt.strip()
            if not prompt:
                return
            ok_guard, guard_msg, new_ts = check_input_guard(
                prompt, st.session_state.get("request_timestamps")
            )
            st.session_state["request_timestamps"] = new_ts
            st.session_state["messages"].append({"role": "user", "content": prompt})
            with st.chat_message("user"):
                st.markdown(prompt)

            if not ok_guard:
                reply = {
                    "role": "assistant",
                    "original_question": prompt,
                    "intent": "OUT_OF_SCOPE",
                    "status": "unsupported",
                    "answer": guard_msg or "Request blocked.",
                    "verified": True,
                    "flags": ["blocked by input guard"],
                    "sql": None,
                    "tries": 0,
                    "table": None,
                    "suggestions": [],
                    "source": SOURCE,
                    "latency_s": 0.0,
                }
                log_interaction(prompt, "BLOCKED", None, 0, True, reply["flags"], 0.0)
                st.session_state["messages"].append(reply)
                _render_assistant_message(reply, len(st.session_state["messages"]) - 1)
                return

            history = [
                {"role": m["role"], "content": m.get("content") or m.get("answer", "")}
                for m in st.session_state["messages"][:-1]
            ]

            with st.chat_message("assistant"):
                with st.spinner("Thinking and querying 2020 CGWB assessment data..."):
                    try:
                        reply = _run_pipeline(
                            prompt,
                            history,
                            lang_override=st.session_state.get("lang_override", "auto"),
                        )
                    except Exception as exc:
                        reply = {
                            "role": "assistant",
                            "original_question": prompt,
                            "status": "failed",
                            "answer": (
                                "The language model or database service is temporarily unavailable. "
                                "Please check your API configuration or try again in a moment."
                            ),
                            "verified": False,
                            "flags": [f"Service error: {type(exc).__name__}"],
                            "sql": None,
                            "tries": 0,
                            "table": None,
                            "suggestions": [],
                            "source": SOURCE,
                            "latency_s": 0.0,
                        }
                st.session_state["messages"].append(reply)
                _render_assistant_message(reply, len(st.session_state["messages"]) - 1)


if __name__ == "__main__":
    main()
