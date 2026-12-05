# System Limitations & Scope

To maintain scientific and factual integrity, the INGRES Virtual Assistant is strictly scoped to the data and documents present in the repository.

## 1. Data Scope (2020 Assessment Only)
- **What is implemented**: Block-level groundwater resource assessment data from CGWB's **2020 Dynamic Ground Water Resources** dataset (`data/AU2020.geojson` -> `ingres.db`, 7,274 rows across India's states and UTs).
- **Available metrics**: Annual replenishable groundwater resource, natural discharge (non-monsoon), net annual availability, irrigation draft, domestic & industrial draft, total draft, stage of groundwater extraction (`%`), official category (`Safe`, `Semi-Critical`, `Critical`, `Over-Exploited`, `Saline`, `Not Assessed`), block area (`km²`), and coordinates.
- **Units**: All volume figures are in **ham/year** (hectare-metres per year; 1 million ham = 10 BCM).

## 2. Review-1 Features Not Implemented (Explicit Gaps)
While early Review-1 design slides mentioned **historical multi-year trends** and **live India-WRIS integration**, those data sources are **not** present in this release:
- **No historical time series**: Multi-year comparisons (e.g., 2011 vs 2017 vs 2020) are not available in `ingres.db` and are politely refused as `OUT_OF_SCOPE` / `UNSUPPORTED`.
- **No live water-level (depth-to-water) data**: Piezometer/well depth measurements and rainfall records are not in the dataset; questions asking for water levels or rainfall are refused rather than hallucinated.
- **No future forecasting**: Predictive questions ("will X become Over-Exploited by 2030?") are refused.
- **Voice I/O**: Optional voice input/output is deferred to future work; text-based multilingual support (English, Hindi, Kannada, Tamil, Telugu) is implemented instead.

## 3. Technical & Methodological Caveats
- **Category vs. Stage**: Official CGWB `category` labels consider both stage of extraction and long-term water-level trends; therefore, queries must never recompute `category` from `stage_pct` alone.
- **NULLs vs. Zeros**: `Not Assessed` and some `Saline` blocks (370 rows) have `NULL` numeric values; `natural_discharge_non_monsoon` is `NULL` for 638 rows. `NULL` means not reported, never zero.
- **RAG Document Coverage**: Conceptual answers are strictly bounded by PDFs in `docs/` (`CGWB_Dynamic_GW_2025.pdf`). If retrieved chunks fall below the relevance threshold, the assistant responds `"Not found in the available documents."`
