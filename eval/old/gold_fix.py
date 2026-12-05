"""Look into the gold queries that --check-gold flagged.  Run from the project folder:
    python gold_fix.py
"""
import sqlite3

con = sqlite3.connect("ingres.db")


def show(title, sql):
    print("\n" + title)
    rows = con.execute(sql).fetchall()
    for r in rows:
        print("  ", r)
    if not rows:
        print("   (no rows)")


show("Q08: Karnataka districts that look like Kalburagi (district, category, blocks)",
     "SELECT district, category, COUNT(*) FROM blocks WHERE state_name='Karnataka' "
     "AND (district LIKE 'Gul%' OR district LIKE 'Kal%' OR district LIKE 'Kul%') GROUP BY district, category")

show("Q08: Karnataka districts that have Over-Exploited blocks",
     "SELECT district, COUNT(*) FROM blocks WHERE state_name='Karnataka' AND category='Over-Exploited' "
     "GROUP BY district ORDER BY 2 DESC")

show("Q17 ties: top 3 states by Over-Exploited blocks",
     "SELECT state_name, COUNT(*) FROM blocks WHERE category='Over-Exploited' "
     "GROUP BY state_name ORDER BY 2 DESC LIMIT 3")

show("Q19 ties: top 3 Karnataka districts by Safe blocks",
     "SELECT district, COUNT(*) FROM blocks WHERE state_name='Karnataka' AND category='Safe' "
     "GROUP BY district ORDER BY 2 DESC LIMIT 3")

show("Q27: the 'Reserved Forest' rows in Vellore",
     "SELECT block, district, state_name, category, annual_replenishable_resource, area_km2 "
     "FROM blocks WHERE block LIKE 'Reserve%' AND district='Vellore'")

show("Q46: which 'districts' look like forests rather than districts (Tamil Nadu)",
     "SELECT district, COUNT(*) FROM blocks WHERE state_name='Tamil Nadu' AND district LIKE '%Forest%' GROUP BY district")
