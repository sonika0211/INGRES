"""Visualizations (Plotly charts and maps) for the INGRES chatbot."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

CATEGORY_COLORS = {
    "Safe": "#2ecc71",
    "Semi-Critical": "#f1c40f",
    "Critical": "#e67e22",
    "Over-Exploited": "#e74c3c",
    "Saline": "#9b59b6",
    "Not Assessed": "#95a5a6",
}
CATEGORY_ORDER = ["Safe", "Semi-Critical", "Critical", "Over-Exploited", "Saline", "Not Assessed"]
MAX_CHOROPLETH_POLYGONS = 250

_GEO_FEATURE_CACHE: dict[str, dict[int, dict[str, Any]]] = {}

_VOLUME_KEYS = ("recharge", "replenishable", "discharge", "availability", "draft", "resource", "ham")
_PCT_KEYS = ("stage", "pct", "percent", "share")


def column_label(col: str) -> str:
    """Format a DataFrame column name with units where applicable."""
    c = str(col)
    low = c.lower()
    pretty = c.replace("_", " ").strip().title()
    if any(k in low for k in _PCT_KEYS) and "%" not in pretty:
        return f"{pretty} (%)"
    if any(k in low for k in _VOLUME_KEYS) and "ham" not in low:
        return f"{pretty} (ham/year)"
    if "ham" in low and "year" not in low:
        return f"{pretty} (ham/year)"
    if "area_km2" in low:
        return "Area (km²)"
    return pretty


def _is_numeric(series: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series)


def auto_chart(df: pd.DataFrame | None) -> go.Figure | None:
    """Choose and build an appropriate Plotly chart from a query result DataFrame.

    Returns None for single values, empty tables, or tables without numeric columns.
    """
    if df is None or df.empty or len(df) <= 1:
        return None

    ignore = {"block_id", "lat", "lon", "year"}
    plot_cols = [c for c in df.columns if str(c).lower() not in ignore]
    work = df[plot_cols].copy()

    num_cols = [c for c in work.columns if _is_numeric(work[c]) and work[c].notna().any()]
    cat_cols = [c for c in work.columns if c not in num_cols]
    if not num_cols:
        return None

    # 1. Pie/donut for category counts (e.g. category + count)
    if "category" in cat_cols and len(num_cols) == 1 and len(work) <= 8 and len(cat_cols) == 1:
        val_col = num_cols[0]
        fig = px.pie(
            work,
            names="category",
            values=val_col,
            hole=0.45,
            color="category",
            color_discrete_map=CATEGORY_COLORS,
            category_orders={"category": CATEGORY_ORDER},
            title=f"{column_label(val_col)} by Category",
        )
        fig.update_traces(textposition="inside", textinfo="percent+label")
        fig.update_layout(margin=dict(t=45, b=20, l=20, r=20), height=360)
        return fig

    # 2. Scatter when there are >= 2 numeric columns and >= 3 rows
    if len(num_cols) >= 2 and len(work) >= 3:
        x_col, y_col = num_cols[0], num_cols[1]
        hover_col = next((c for c in ("block", "district", "state_name") if c in cat_cols), cat_cols[0] if cat_cols else None)
        color_col = "category" if "category" in cat_cols else None
        fig = px.scatter(
            work,
            x=x_col,
            y=y_col,
            color=color_col,
            color_discrete_map=CATEGORY_COLORS if color_col else None,
            hover_name=hover_col,
            labels={x_col: column_label(x_col), y_col: column_label(y_col)},
            title=f"{column_label(y_col)} vs {column_label(x_col)}",
        )
        fig.update_layout(margin=dict(t=45, b=35, l=40, r=20), height=380)
        return fig

    # 3. Bar chart for rankings / group-by results
    if cat_cols:
        label_col = next((c for c in ("block", "district", "state_name", "category") if c in cat_cols), cat_cols[0])
        val_col = num_cols[0]
        bar_df = work.head(25).copy()
        if label_col != "category" and len(cat_cols) >= 2:
            # Make compound label if e.g. district + block both exist
            other = [c for c in ("district", "state_name") if c in cat_cols and c != label_col]
            if other and bar_df[label_col].duplicated().any():
                bar_df["_label"] = bar_df[label_col].astype(str) + " (" + bar_df[other[0]].astype(str) + ")"
                label_col = "_label"

        color_col = "category" if "category" in bar_df.columns and label_col != "category" else (
            "category" if label_col == "category" else None
        )
        horizontal = len(bar_df) > 8 or bar_df[label_col].astype(str).str.len().max() > 14
        if horizontal:
            bar_df = bar_df.iloc[::-1]
            fig = px.bar(
                bar_df,
                x=val_col,
                y=label_col,
                orientation="h",
                color=color_col,
                color_discrete_map=CATEGORY_COLORS if color_col else None,
                labels={val_col: column_label(val_col), label_col: column_label(label_col)},
                title=f"{column_label(val_col)} by {column_label(label_col)}",
            )
        else:
            fig = px.bar(
                bar_df,
                x=label_col,
                y=val_col,
                color=color_col,
                color_discrete_map=CATEGORY_COLORS if color_col else None,
                labels={val_col: column_label(val_col), label_col: column_label(label_col)},
                title=f"{column_label(val_col)} by {column_label(label_col)}",
            )
        fig.update_layout(margin=dict(t=45, b=35, l=40, r=20), height=min(520, max(340, 26 * len(bar_df) + 120)))
        return fig

    return None


def _query_ro(db_path: Path | str, sql: str, params: tuple[Any, ...] = ()) -> pd.DataFrame:
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        return pd.read_sql_query(sql, con, params=params)
    finally:
        con.close()


def _load_geojson_features(geojson_path: Path | str) -> dict[int, dict[str, Any]]:
    key = str(Path(geojson_path).resolve())
    if key not in _GEO_FEATURE_CACHE:
        with open(geojson_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        by_id: dict[int, dict[str, Any]] = {}
        for feat in data.get("features", []):
            bid = feat.get("properties", {}).get("block_id")
            if bid is not None:
                by_id[int(bid)] = feat
        _GEO_FEATURE_CACHE[key] = by_id
    return _GEO_FEATURE_CACHE[key]


def _estimate_zoom(lats: pd.Series, lons: pd.Series) -> float:
    span = max(float(lats.max() - lats.min()), float(lons.max() - lons.min()), 0.2)
    if span > 18:
        return 3.8
    if span > 10:
        return 4.8
    if span > 5:
        return 5.6
    if span > 2:
        return 6.6
    return 7.8


def _resolve_block_map_df(df: pd.DataFrame, db_path: Path | str) -> pd.DataFrame:
    """Fetch block_id, category, lat, lon, stage_pct for block-level result rows."""
    if "block_id" in df.columns:
        ids = [int(x) for x in df["block_id"].dropna().unique()[:2000]]
        if not ids:
            return pd.DataFrame()
        marks = ",".join("?" * len(ids))
        return _query_ro(
            db_path,
            f"SELECT block_id, block, district, state_name, category, stage_pct, lat, lon "
            f"FROM blocks WHERE block_id IN ({marks})",
            tuple(ids),
        )

    # Fallback lookup by block (+ district / state_name) when block_id is absent
    if "block" not in df.columns:
        return pd.DataFrame()
    parts = []
    for _, row in df.head(200).iterrows():
        clauses = ["block = ?"]
        params: list[Any] = [row["block"]]
        if "district" in df.columns and pd.notna(row.get("district")):
            clauses.append("district = ?")
            params.append(row["district"])
        if "state_name" in df.columns and pd.notna(row.get("state_name")):
            clauses.append("state_name = ?")
            params.append(row["state_name"])
        part = _query_ro(
            db_path,
            "SELECT block_id, block, district, state_name, category, stage_pct, lat, lon "
            f"FROM blocks WHERE {' AND '.join(clauses)}",
            tuple(params),
        )
        if not part.empty:
            parts.append(part)
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts, ignore_index=True).drop_duplicates(subset=["block_id"])


def auto_map(
    df: pd.DataFrame | None,
    db_path: Path | str,
    geojson_path: Path | str,
    max_polygons: int = MAX_CHOROPLETH_POLYGONS,
) -> go.Figure | None:
    """Build a choropleth (blocks) or scatter map (large block sets / districts / states)."""
    if df is None or df.empty:
        return None

    cols = set(df.columns)
    if "block_id" in cols or "block" in cols:
        mdf = _resolve_block_map_df(df, db_path)
        if mdf.empty:
            return None
        center = {"lat": float(mdf["lat"].mean()), "lon": float(mdf["lon"].mean())}
        zoom = _estimate_zoom(mdf["lat"], mdf["lon"])

        geo_path = Path(geojson_path)
        if len(mdf) <= max_polygons and geo_path.exists():
            by_id = _load_geojson_features(geo_path)
            feats = [by_id[int(bid)] for bid in mdf["block_id"] if int(bid) in by_id]
            if feats:
                sub_geo = {"type": "FeatureCollection", "features": feats}
                fig = px.choropleth_map(
                    mdf,
                    geojson=sub_geo,
                    locations="block_id",
                    featureidkey="properties.block_id",
                    color="category",
                    color_discrete_map=CATEGORY_COLORS,
                    category_orders={"category": CATEGORY_ORDER},
                    hover_name="block",
                    hover_data={"district": True, "state_name": True, "stage_pct": ":.1f", "block_id": False},
                    center=center,
                    zoom=zoom,
                    opacity=0.72,
                    map_style="carto-positron",
                    title=f"Block-level Map ({len(mdf)} blocks)",
                )
                fig.update_layout(margin=dict(t=42, b=10, l=10, r=10), height=460)
                return fig

        # Scatter-map fallback when polygon count exceeds cap or geojson is absent
        fig = px.scatter_map(
            mdf,
            lat="lat",
            lon="lon",
            color="category",
            color_discrete_map=CATEGORY_COLORS,
            category_orders={"category": CATEGORY_ORDER},
            hover_name="block",
            hover_data={"district": True, "state_name": True, "stage_pct": ":.1f", "lat": False, "lon": False},
            center=center,
            zoom=zoom,
            map_style="carto-positron",
            title=f"Block Locations ({len(mdf)} blocks)",
        )
        fig.update_traces(marker=dict(size=8, opacity=0.85))
        fig.update_layout(margin=dict(t=42, b=10, l=10, r=10), height=460)
        return fig

    if "district" in cols:
        dists = [str(d) for d in df["district"].dropna().unique()[:200]]
        if not dists:
            return None
        marks = ",".join("?" * len(dists))
        params: list[Any] = list(dists)
        state_clause = ""
        if "state_name" in cols:
            states = [str(s) for s in df["state_name"].dropna().unique()[:50]]
            if states:
                s_marks = ",".join("?" * len(states))
                state_clause = f" AND state_name IN ({s_marks})"
                params.extend(states)
        agg = _query_ro(
            db_path,
            f"""
            SELECT state_name, district, AVG(lat) AS lat, AVG(lon) AS lon,
                   COUNT(*) AS blocks,
                   ROUND(SUM(draft_total) * 100.0 / NULLIF(SUM(net_annual_availability), 0), 1) AS stage_pct
            FROM blocks
            WHERE district IN ({marks}){state_clause}
            GROUP BY state_name, district
            """,
            tuple(params),
        )
        if agg.empty:
            return None
        return _point_aggregate_map(agg, label_col="district", title=f"District Map ({len(agg)} districts)")

    if "state_name" in cols:
        states = [str(s) for s in df["state_name"].dropna().unique()[:50]]
        if not states:
            return None
        marks = ",".join("?" * len(states))
        agg = _query_ro(
            db_path,
            f"""
            SELECT state_name, AVG(lat) AS lat, AVG(lon) AS lon,
                   COUNT(*) AS blocks,
                   ROUND(SUM(draft_total) * 100.0 / NULLIF(SUM(net_annual_availability), 0), 1) AS stage_pct
            FROM blocks
            WHERE state_name IN ({marks})
            GROUP BY state_name
            """,
            tuple(states),
        )
        if agg.empty:
            return None
        return _point_aggregate_map(agg, label_col="state_name", title=f"State Map ({len(agg)} states)")

    return None


def _point_aggregate_map(agg: pd.DataFrame, label_col: str, title: str) -> go.Figure:
    agg = agg.copy()
    agg["stage_pct"] = agg["stage_pct"].fillna(0.0)
    agg["size_metric"] = np.clip(agg["blocks"], 5, 60)
    center = {"lat": float(agg["lat"].mean()), "lon": float(agg["lon"].mean())}
    zoom = _estimate_zoom(agg["lat"], agg["lon"])
    fig = px.scatter_map(
        agg,
        lat="lat",
        lon="lon",
        size="size_metric",
        color="stage_pct",
        color_continuous_scale="YlOrRd",
        hover_name=label_col,
        hover_data={"blocks": True, "stage_pct": ":.1f", "lat": False, "lon": False, "size_metric": False},
        labels={"stage_pct": "Stage (%)"},
        center=center,
        zoom=zoom,
        size_max=22,
        map_style="carto-positron",
        title=title,
    )
    fig.update_layout(margin=dict(t=42, b=10, l=10, r=10), height=460)
    return fig


def explorer_states(db_path: Path | str) -> list[str]:
    """Return sorted list of state names in the database (zero LLM calls)."""
    df = _query_ro(
        db_path,
        "SELECT DISTINCT state_name FROM blocks WHERE state_name IS NOT NULL ORDER BY state_name",
    )
    return df["state_name"].tolist()


def explorer_state_data(db_path: Path | str, state_name: str) -> dict[str, pd.DataFrame]:
    """Return summary KPIs, category distribution, top Over-Exploited districts, and block rows."""
    is_all = state_name == "All India"
    where = "" if is_all else "WHERE state_name = ?"
    params: tuple[Any, ...] = () if is_all else (state_name,)

    kpis = _query_ro(
        db_path,
        f"""
        SELECT COUNT(*) AS total_blocks,
               SUM(CASE WHEN category = 'Safe' THEN 1 ELSE 0 END) AS safe_blocks,
               SUM(CASE WHEN category = 'Semi-Critical' THEN 1 ELSE 0 END) AS semi_critical_blocks,
               SUM(CASE WHEN category = 'Critical' THEN 1 ELSE 0 END) AS critical_blocks,
               SUM(CASE WHEN category = 'Over-Exploited' THEN 1 ELSE 0 END) AS over_exploited_blocks,
               ROUND(SUM(CASE WHEN category IN ('Safe','Semi-Critical','Critical','Over-Exploited')
                              THEN draft_total END) * 100.0 /
                     NULLIF(SUM(CASE WHEN category IN ('Safe','Semi-Critical','Critical','Over-Exploited')
                                     THEN net_annual_availability END), 0), 1) AS stage_pct,
               ROUND(SUM(CASE WHEN category IN ('Safe','Semi-Critical','Critical','Over-Exploited')
                              THEN net_annual_availability END), 1) AS total_availability_ham,
               ROUND(SUM(CASE WHEN category IN ('Safe','Semi-Critical','Critical','Over-Exploited')
                              THEN draft_total END), 1) AS total_draft_ham
        FROM blocks {where}
        """,
        params,
    )

    cats = _query_ro(
        db_path,
        f"""
        SELECT category, COUNT(*) AS blocks
        FROM blocks {where}
        GROUP BY category
        ORDER BY blocks DESC
        """,
        params,
    )

    oe_where = "WHERE category = 'Over-Exploited'" if is_all else "WHERE state_name = ? AND category = 'Over-Exploited'"
    oe_dists = _query_ro(
        db_path,
        f"""
        SELECT state_name, district, COUNT(*) AS over_exploited_blocks,
               ROUND(AVG(stage_pct), 1) AS mean_block_stage_pct
        FROM blocks {oe_where}
        GROUP BY state_name, district
        ORDER BY over_exploited_blocks DESC, mean_block_stage_pct DESC
        LIMIT 15
        """,
        params,
    )

    blocks_df = _query_ro(
        db_path,
        f"""
        SELECT block_id, block, district, state_name, category, stage_pct,
               annual_replenishable_resource, net_annual_availability, draft_total, lat, lon
        FROM blocks {where}
        ORDER BY stage_pct DESC
        LIMIT 1500
        """,
        params,
    )

    return {"kpis": kpis, "categories": cats, "oe_districts": oe_dists, "blocks": blocks_df}

