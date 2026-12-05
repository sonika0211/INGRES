# Database: ingres.db (SQLite)

## Table: blocks
One row per groundwater assessment block in India, from the 2020 assessment.

| Column | Type | Meaning |
|---|---|---|
| block_id | INTEGER | Unique row id |
| block | TEXT | Block (taluk/mandal) name, Title Case |
| district | TEXT | District name, Title Case |
| state_code | TEXT | Two-letter state code, e.g. KA |
| state_name | TEXT | Full state name, e.g. Karnataka |
| category | TEXT | Official status: Safe, Semi-Critical, Critical, Over-Exploited, Saline, Not Assessed |
| category_code | TEXT | Short code for category |
| stage_pct | REAL | Stage of groundwater development (%): `draft_total / net_annual_availability * 100` |
| annual_replenishable_resource | REAL | Annual groundwater recharge (`ham/year`, hectare-metres per year; 1 million ham = 10 BCM) |
| natural_discharge_non_monsoon | REAL | Natural discharge in non-monsoon season (`ham/year`) |
| net_annual_availability | REAL | Extractable resource: recharge minus natural discharge (`ham/year`) |
| draft_irrigation | REAL | Annual extraction for irrigation (`ham/year`) |
| draft_domestic_industrial | REAL | Annual extraction for domestic and industrial use (`ham/year`) |
| draft_total | REAL | Total annual extraction: irrigation + domestic/industrial (`ham/year`) |
| area_km2 | REAL | Block area in square km |
| lat, lon | REAL | Representative point inside the block (for maps) |
| year | INTEGER | Assessment year (2020) |

## Rules
- Volumes are in **ham/year** (hectare-metres per year), confirmed against the CGWB 2020 Dynamic Ground Water Resources methodology (national total recharge in `ingres.db` = 43.61 million ham = 436.15 BCM).
- NULL in any numeric column means "not assessed / no data", never zero. `natural_discharge_non_monsoon` is NULL for some assessed blocks.
- `category` is the official label (`Safe`, `Semi-Critical`, `Critical`, `Over-Exploited`, `Saline`, `Not Assessed`). Never recompute it from `stage_pct`, because the official method also considers water-level trends.
- Stage thresholds for reference only: Safe <=70%, Semi-Critical 70-90%, Critical 90-100%, Over-Exploited >100%.
- Use `category = 'Over-Exploited'` with a hyphen. For rankings, averages, sums, and category counts of assessed blocks, restrict to `category IN ('Safe','Semi-Critical','Critical','Over-Exploited')`.
- District- and state-level stage of extraction must be computed from sums over assessed blocks: `ROUND(SUM(draft_total) * 100.0 / NULLIF(SUM(net_annual_availability), 0), 1)`. Never average `stage_pct`.
- Match place names with `=` or `IN`; `validator.py` resolves casing and known aliases (`ALIASES`) and raises a clarification with fuzzy suggestions on typos.
- Only the 2020 block-level assessment exists. There is no historical time series and no water-level (depth) data.

## Example questions and SQL
Q: How many over-exploited blocks are in Karnataka?
```sql
SELECT COUNT(*) FROM blocks WHERE state_name = 'Karnataka' AND category = 'Over-Exploited';
```

Q: Top 5 districts in Punjab by total groundwater draft
```sql
SELECT district, SUM(draft_total) AS total_draft_ham
FROM blocks
WHERE state_name = 'Punjab'
  AND category IN ('Safe','Semi-Critical','Critical','Over-Exploited')
GROUP BY district
ORDER BY total_draft_ham DESC
LIMIT 5;
```

Q: Top 5 districts in Punjab by stage of extraction
```sql
SELECT district,
       ROUND(SUM(draft_total) * 100.0 / NULLIF(SUM(net_annual_availability), 0), 1) AS district_stage_pct
FROM blocks
WHERE state_name = 'Punjab'
  AND category IN ('Safe','Semi-Critical','Critical','Over-Exploited')
GROUP BY district
ORDER BY district_stage_pct DESC
LIMIT 5;
```