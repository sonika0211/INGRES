"""SQL validation for the INGRES chatbot.

validate(sql, schema) -> safe SQL string, or raises ValidationError.
run_readonly(db_path, sql) -> (columns, rows), executed on a read-only connection.
"""
import re
import sqlite3
import time
from pathlib import Path

import sqlglot
from rapidfuzz import fuzz, process
from sqlglot import exp

NAME_COLUMNS = ("state_name", "district", "block")   # columns whose values we check
MAX_ROWS = 200


def norm(s):
    """lower-case, letters and digits only: 'Chanditala -II' -> 'chanditalaii'."""
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


# Alternative spellings -> spelling you expect in the data, per column.
# Keys are written naturally and normalised below. An alias is only used when its target
# really exists in the database, so wrong or one-sided entries are harmless.
# Run: SELECT DISTINCT district FROM blocks ORDER BY 1;   and adjust to the real spellings.
_RAW_ALIASES = {
    "state_name": {
        "Orissa": "Odisha",
        "Pondicherry": "Puducherry",
        "Uttaranchal": "Uttarakhand",
        "Jammu & Kashmir": "Jammu and Kashmir",
        "J&K": "Jammu and Kashmir",
        "Andaman & Nicobar": "Andaman and Nicobar Islands",
        "Andaman & Nicobar Islands": "Andaman and Nicobar Islands",
        "Dadra & Nagar Haveli": "Dadra and Nagar Haveli",
        "Daman & Diu": "Daman and Diu",
        "NCT of Delhi": "Delhi",
        "New Delhi": "Delhi",
    },
    "district": {
        "Bengaluru Urban": "Bangalore Urban",
        "Bengaluru Rural": "Bangalore Rural",
        "Madras": "Chennai",
        "Gurgaon": "Gurugram",
        "Mysore": "Mysuru",
        "Belgaum": "Belagavi",
        "Gulbarga": "Kalburagi",
        "Kalaburagi": "Kalburagi",
        "Shivamogga": "Shimoga",
        "Tumakuru": "Tumkur",
        "Allahabad": "Prayagraj",
        "Calcutta": "Kolkata",
        "Baroda": "Vadodara",
        "Trivandrum": "Thiruvananthapuram",
        "Cochin": "Ernakulam",
        "Trichur": "Thrissur",
        "Quilon": "Kollam",
        "Alleppey": "Alappuzha",
        "Palghat": "Palakkad",
        "Cannanore": "Kannur",
        "Calicut": "Kozhikode",
        "Trichy": "Tiruchirappalli",
        "Tanjore": "Thanjavur",
        "Kanyakumari": "Kanniyakumari",
        "Pondicherry": "Puducherry",
        "Vizag": "Visakhapatnam",
        "Banaras": "Varanasi",
        "Benares": "Varanasi",
        "Simla": "Shimla",
        "Vijayapura": "Bijapur",
        "Ballari": "Bellary",
        "Chikkaballapur": "Chikballapur",
        "Chikkaballapura": "Chikballapur",
        "Chikkamagaluru": "Chikmagalur",
        "Mangalore": "Dakshina Kannada",
        "Mangaluru": "Dakshina Kannada",
        "Poona": "Pune",
        "Narmadapuram": "Hoshangabad",
        "Nuh": "Mewat",
    },
    "block": {},
}
ALIASES = {col: {norm(k): v for k, v in m.items()} for col, m in _RAW_ALIASES.items()}
_PREFIX_ALIASES = {"district": {"bengaluru": "Bangalore"}}


class ValidationError(Exception):
    """kind is one of: 'syntax', 'unsafe', 'schema', 'entity'."""

    def __init__(self, message, kind="syntax", suggestions=None):
        super().__init__(message)
        self.kind = kind
        self.suggestions = suggestions or []


class SchemaInfo:
    """Reads table/column names and the list of valid place names from the database."""

    def __init__(self, db_path):
        self.db_path = str(db_path)
        if not Path(self.db_path).exists():
            raise FileNotFoundError(f"Database not found: {self.db_path}. Run build_db.py first.")
        con = sqlite3.connect(self.db_path)
        self.tables = {}
        for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            self.tables[t.lower()] = {r[1].lower() for r in con.execute(f'PRAGMA table_info("{t}")')}
        self.names = {c: {} for c in NAME_COLUMNS}
        for t, cols in self.tables.items():
            for c in NAME_COLUMNS:
                if c in cols:
                    for (v,) in con.execute(f'SELECT DISTINCT "{c}" FROM "{t}" WHERE "{c}" IS NOT NULL'):
                        self.names[c][norm(v)] = v
        # where each block name occurs: norm(block) -> {(state_name, district), ...}
        self.block_places = {}
        if "blocks" in self.tables and set(NAME_COLUMNS) <= self.tables["blocks"]:
            for b, d, s in con.execute("SELECT DISTINCT block, district, state_name FROM blocks"):
                self.block_places.setdefault(norm(b), set()).add((s, d))
        con.close()


def _resolve(column, value, schema):
    """Return the exact stored spelling of a place name, or raise with suggestions."""
    known = schema.names.get(column, {})
    n = norm(value)
    if n in known:                                   # 1. exact (ignoring case/punctuation)
        return known[n]
    alias = ALIASES.get(column, {}).get(n)           # 2. known alternative spelling
    if alias and norm(alias) in known:
        return known[norm(alias)]
    prefix_alias = _PREFIX_ALIASES.get(column, {}).get(n)
    search_val = prefix_alias or value
    substring_hits = sorted(v for k, v in known.items() if norm(search_val) and norm(search_val) in k)
    if prefix_alias and substring_hits:
        suggestions = substring_hits[:3]
    else:
        hits = process.extract(search_val, list(known.values()), scorer=fuzz.WRatio,
                               limit=3, score_cutoff=70)   # 3. ask the user
        suggestions = list(dict.fromkeys(substring_hits[:3] + [h[0] for h in hits]))[:3]
    raise ValidationError(f"{column} '{value}' was not found in the data.", "entity", suggestions)


def _literals(stmt, column):
    """String values that `column` is compared to with = or IN."""
    vals = set()
    for node in stmt.find_all(exp.EQ):
        for a, b in ((node.this, node.expression), (node.expression, node.this)):
            if (isinstance(a, exp.Column) and a.name.lower() == column
                    and isinstance(b, exp.Literal) and b.is_string):
                vals.add(b.name)
    for node in stmt.find_all(exp.In):
        if isinstance(node.this, exp.Column) and node.this.name.lower() == column:
            vals.update(x.name for x in node.expressions
                        if isinstance(x, exp.Literal) and x.is_string)
    return vals


def _check_ambiguous_blocks(stmt, schema):
    """A block name that exists in several places must be narrowed by state or district."""
    blocks = _literals(stmt, "block")
    if not blocks:
        return
    states, districts = _literals(stmt, "state_name"), _literals(stmt, "district")
    for b in blocks:
        places = {(s, d) for s, d in schema.block_places.get(norm(b), set())
                  if (not states or s in states) and (not districts or d in districts)}
        if len(places) > 1:
            options = [f"{b} ({d}, {s})"
                       for s, d in sorted(places, key=lambda p: (str(p[0]), str(p[1])))[:6]]
            raise ValidationError(
                f"Block '{b}' exists in {len(places)} districts, so I need to know which one you mean.",
                "entity", options)


def validate(sql, schema):
    sql = sql.strip().rstrip(";").strip()
    try:
        parsed = sqlglot.parse(sql, read="sqlite")
    except sqlglot.errors.SqlglotError as e:
        raise ValidationError(f"The SQL could not be parsed: {e}", "syntax")
    parsed = [p for p in parsed if p is not None]
    if len(parsed) != 1:
        raise ValidationError("Exactly one SQL statement is allowed.", "unsafe")
    stmt = parsed[0]
    if not isinstance(stmt, (exp.Select, exp.Union)):
        raise ValidationError("Only SELECT statements are allowed.", "unsafe")

    # ---- tables ----
    ctes = {c.alias.lower() for c in stmt.find_all(exp.CTE)}
    alias_to_table, used = {}, set()
    for t in stmt.find_all(exp.Table):
        name = t.name.lower()
        if name in ctes:
            continue
        if name not in schema.tables:
            raise ValidationError(
                f"Unknown table '{t.name}'. Available tables: {', '.join(sorted(schema.tables))}.",
                "schema")
        used.add(name)
        alias_to_table[(t.alias or t.name).lower()] = name

    # ---- columns ----
    select_aliases = {a.alias.lower() for a in stmt.find_all(exp.Alias)}
    allowed = set().union(*(schema.tables[t] for t in used)) if used else set()
    for col in stmt.find_all(exp.Column):
        name = col.name.lower()
        if name in select_aliases:
            continue
        if col.table:
            tbl = alias_to_table.get(col.table.lower())
            if tbl and name not in schema.tables[tbl]:
                raise ValidationError(f"Table '{tbl}' has no column '{col.name}'.", "schema")
            continue
        if name not in allowed:
            raise ValidationError(
                f"Unknown column '{col.name}'. If it was meant as a text value, put it in single "
                f"quotes. Columns available: {', '.join(sorted(allowed))}.", "schema")

    # ---- make place-name filters checkable ----
    # LOWER(district) = 'pune'  ->  district = 'pune'   (spelling is fixed below)
    for fn in list(stmt.find_all(exp.Lower, exp.Upper)):
        if isinstance(fn.this, exp.Column) and fn.this.name.lower() in NAME_COLUMNS:
            fn.replace(fn.this.copy())
    # Handle LIKE / ILIKE on place-name columns:
    # - Without wildcards: turn into '=' so exact/alias/fuzzy resolution runs.
    # - With outer wildcards ('%foo%', 'foo%', '%foo') and >=3 chars inside: rewrite aliases
    #   (e.g. '%Mysore%' -> '%Mysuru%') and catch typos that match nothing at all.
    like_types = (exp.Like, exp.ILike) if hasattr(exp, "ILike") else (exp.Like,)
    for node in list(stmt.find_all(*like_types)):
        col, pat = node.this, node.expression
        if (isinstance(col, exp.Column) and col.name.lower() in NAME_COLUMNS
                and isinstance(pat, exp.Literal) and pat.is_string):
            raw_pat = pat.name
            if "%" not in raw_pat and "_" not in raw_pat:
                node.replace(exp.EQ(this=col.copy(), expression=pat.copy()))
                continue
            m = re.fullmatch(r"(%?)(.+?)(%?)", raw_pat)
            if m and "%" not in m.group(2) and "_" not in m.group(2):
                lead, inner, trail = m.groups()
                col_name = col.name.lower()
                n = norm(inner)
                if len(n) >= 3:
                    known = schema.names.get(col_name, {})
                    if n in known:
                        node.replace(exp.Like(this=col.copy(),
                                              expression=exp.Literal.string(f"{lead}{known[n]}{trail}")))
                    elif (alias := ALIASES.get(col_name, {}).get(n)) and norm(alias) in known:
                        node.replace(exp.Like(this=col.copy(),
                                              expression=exp.Literal.string(f"{lead}{known[norm(alias)]}{trail}")))
                    elif (pfx := _PREFIX_ALIASES.get(col_name, {}).get(n)):
                        node.replace(exp.Like(this=col.copy(),
                                              expression=exp.Literal.string(f"{lead}{pfx}{trail}")))
                    elif not any(n in k for k in known):
                        _resolve(col_name, inner, schema)

    # ---- place names: fix spelling/case, or ask the user ----
    def check(column_node, literal_nodes):
        if not isinstance(column_node, exp.Column):
            return
        col = column_node.name.lower()
        if col not in NAME_COLUMNS:
            return
        for lit in literal_nodes:
            if isinstance(lit, exp.Literal) and lit.is_string:
                lit.replace(exp.Literal.string(_resolve(col, lit.name, schema)))

    for node in list(stmt.find_all(exp.EQ, exp.NEQ)):
        check(node.this, [node.expression])
        check(node.expression, [node.this])
    for node in list(stmt.find_all(exp.In)):
        check(node.this, node.expressions)

    # ---- block name shared by several districts/states ----
    _check_ambiguous_blocks(stmt, schema)

    # ---- row limit ----
    if not stmt.args.get("limit"):
        stmt = stmt.limit(MAX_ROWS)
    return stmt.sql(dialect="sqlite")


def inject_block_id(sql: str, schema: SchemaInfo) -> str:
    """Safely add block_id to a block-level SELECT if not already present, for map rendering."""
    if "blocks" not in schema.tables or "block_id" not in schema.tables["blocks"]:
        return sql
    try:
        stmt = sqlglot.parse_one(sql, read="sqlite")
    except sqlglot.errors.SqlglotError:
        return sql
    if not isinstance(stmt, exp.Select):
        return sql
    if stmt.args.get("group") or stmt.args.get("distinct") or list(stmt.find_all(exp.AggFunc)):
        return sql
    tables = [t for t in stmt.find_all(exp.Table) if t.name.lower() == "blocks"]
    if len(tables) != 1 or len(list(stmt.find_all(exp.Table))) != 1:
        return sql
    selected_cols = []
    for expr in stmt.expressions:
        if isinstance(expr, exp.Star):
            return sql
        col = expr.this if isinstance(expr, exp.Alias) else expr
        if isinstance(col, exp.Column):
            selected_cols.append(col.name.lower())
    if "block" not in selected_cols or "block_id" in selected_cols:
        return sql
    tbl_alias = tables[0].alias or None
    stmt.append("expressions", exp.column("block_id", table=tbl_alias))
    return stmt.sql(dialect="sqlite")


def run_readonly(db_path, sql, timeout_s=10):
    """Execute on a read-only connection with a time limit."""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    start = time.time()
    con.set_progress_handler(lambda: 1 if time.time() - start > timeout_s else 0, 100000)
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
    finally:
        con.close()
    return cols, rows
