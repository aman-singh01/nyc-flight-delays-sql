"""Run sql/02_nycflights13_analysis.sql in DuckDB and print every result.

Usage:  python run_analysis.py data/nycflights13_flights.csv sql/02_nycflights13_analysis.sql
Needs:  pip install duckdb
"""
import re
import sys

import duckdb

csv_path, sql_path = sys.argv[1], sys.argv[2]
weather_path = sys.argv[3] if len(sys.argv) > 3 else ""
sql = open(sql_path, encoding="utf-8").read().replace(":csv_path", csv_path.replace("\\", "/")).replace(":weather_path", weather_path.replace("\\", "/"))
sql = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
con = duckdb.connect()
for i, stmt in enumerate((s.strip() for s in sql.split(";")), 1):
    if not stmt:
        continue
    cur = con.execute(stmt)
    if stmt.upper().startswith(("SELECT", "WITH")):
        cols = [c[0] for c in cur.description]
        print(f"\n[{i}] " + re.sub(r"\s+", " ", stmt)[:90])
        print(" | ".join(cols))
        for row in cur.fetchall():
            print(" | ".join(str(v) for v in row))
