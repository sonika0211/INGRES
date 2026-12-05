import sqlite3
import sys
from pathlib import Path

DB = Path(__file__).resolve().parent / "ingres.db"

if len(sys.argv) < 2:
    sys.exit("Usage: python lookup.py <part of a name>")

q = f"%{sys.argv[1]}%"
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
rows = con.execute(
    "SELECT DISTINCT state_name, district, block FROM blocks "
    "WHERE district LIKE ? OR block LIKE ? OR state_name LIKE ? "
    "ORDER BY 1, 2, 3 LIMIT 40", (q, q, q)).fetchall()
con.close()

if not rows:
    print("No matches. Try a shorter part of the name.")
for r in rows:
    print(r)