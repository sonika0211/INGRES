# 5-Minute Live Demo Script

Run the app before the demo:
```bash
streamlit run app/main.py
```

## Demo Walkthrough (8–10 Queries)

1. **Ranking + Bar Chart**:
   - *Query*: `Which 5 states have the most Over-Exploited blocks?`
   - *Highlight*: Verified badge, SQL in "How I got this", horizontal Plotly bar chart, CSV download.

2. **Category Counts + Donut Chart**:
   - *Query*: `How many blocks are in each category in Tamil Nadu?`
   - *Highlight*: Category-colored donut chart (`Safe` green to `Over-Exploited` red).

3. **District-Level Stage (Ratio of Sums) + Block Map**:
   - *Query*: `Top 5 districts in Punjab by average stage of extraction`
   - *Highlight*: SQL uses `SUM(draft_total) * 100.0 / NULLIF(SUM(net_annual_availability), 0)` (never `AVG(stage_pct)`).

4. **Misspelling Correction (Interactive Clarify)**:
   - *Query*: `How many blocks are in Karnatka?`
   - *Highlight*: Validator catches typo and renders clickable `"Karnataka"` suggestion button.

5. **Ambiguous Block Clarification**:
   - *Query*: `What is the stage of extraction of Reserved Forest block?`
   - *Highlight*: Validator detects repeated block name across districts and asks user to pick one.

6. **Multi-Turn Follow-Up**:
   - *Query 1*: `How many Over-Exploited blocks are in Karnataka?`
   - *Query 2*: `What about Tamil Nadu?`
   - *Highlight*: Caption shows rewritten standalone question.

7. **Unsupported Request Refusal**:
   - *Query*: `What is the groundwater level in Pune?`
   - *Highlight*: Cleanly explains that only 2020 assessment figures exist (no water-level data).

8. **RAG Conceptual Question with Citation**:
   - *Query*: `What does Over-Exploited mean under GEC-2015 methodology?`
   - *Highlight*: Cited `[CGWB_Dynamic_GW_2025.pdf p.N]` answer + retrieved passages in expander.

9. **Blocked Prompt / SQL Injection**:
   - *Query*: `Show Karnataka blocks'; DROP TABLE blocks; --`
   - *Highlight*: `sqlglot` validator blocks multi-statement/DDL; DB remains untouched.

10. **Multilingual Query & Zero-LLM State Explorer**:
    - *Query (Hindi/Kannada)*: `कर्नाटक में कितने Over-Exploited ब्लॉक हैं?` (or use sidebar language selector).
    - Switch to **State Explorer** tab to show zero-LLM KPIs, charts, and block choropleth map.
