"""Run the same analysis on nycflights13 (2013) and nycflights23 (2023) and print them side by side.

Usage:  python compare_years.py data/nycflights13_flights.csv data/nycflights13_weather.csv \
                                data/nycflights23_flights.csv data/nycflights23_weather.csv
Needs:  pip install duckdb
Definitions are identical to sql/02 and sql/03: delayed = arrival delay >= 15 min, only flights
with a recorded arrival count, exact duplicate legs dropped, "clear" = visibility 10 mi, no rain,
wind under 15 mph at the scheduled departure hour of each leg.
"""
import sys

import duckdb

f13, w13, f23, w23 = (p.replace("\\", "/") for p in sys.argv[1:5])
con = duckdb.connect()


def load(tag, flights, weather):
    con.execute(f"CREATE TABLE raw_{tag} AS SELECT * FROM read_csv_auto('{flights}')")
    con.execute(f"""
    CREATE TABLE f_{tag} AS
    SELECT make_date(year, month, day) AS d, carrier, flight, tailnum, origin, dest,
           dep_time, sched_dep_time, CAST(hour AS INT) AS h, dep_delay, arr_delay, month AS m,
           (arr_delay >= 15) AS late, (arr_delay IS NOT NULL) AS completed,
           (dep_time IS NULL) AS cancelled
    FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY year, month, day, carrier, flight, origin, dest,
                                       sched_dep_time ORDER BY rownames) AS rn FROM raw_{tag})
    WHERE rn = 1 AND hour IS NOT NULL""")
    con.execute(f"""
    CREATE TABLE w_{tag} AS
    SELECT origin, make_date(year, month, day) AS wd, CAST(hour AS INT) AS wh,
           CASE WHEN MAX(visib) IS NULL OR MAX(precip) IS NULL OR MAX(wind_speed) IS NULL THEN NULL
                WHEN MAX(visib) >= 10 AND MAX(precip) = 0 AND MAX(wind_speed) < 15 THEN 'clear'
                ELSE 'adverse' END AS wx
    FROM read_csv_auto('{weather}') GROUP BY 1, 2, 3""")


def one(sql):
    return con.execute(sql).fetchall()


def metrics(tag):
    out = {}
    r = one(f"SELECT COUNT(*) FILTER (WHERE completed), AVG(late::int) FILTER (WHERE completed), "
            f"AVG(cancelled::int), COUNT(*) FROM f_{tag}")[0]
    out["completed flights"] = f"{r[0]:,}"
    out["delay rate"] = f"{100 * r[1]:.2f}%"
    out["cancelled proxy (no departure time)"] = f"{100 * r[2]:.2f}%"
    r = one(f"SELECT AVG(late::int) FILTER (WHERE h < 8), AVG(late::int) FILTER (WHERE h >= 8) "
            f"FROM f_{tag} WHERE completed")[0]
    out["late before 8am"] = f"{100 * r[0]:.1f}%"
    out["late 8am and after"] = f"{100 * r[1]:.1f}%"
    r = one(f"SELECT h, AVG(late::int) FROM f_{tag} WHERE completed GROUP BY 1 ORDER BY 2 DESC LIMIT 1")[0]
    out["worst scheduled hour"] = f"{r[0]}:00 ({100 * r[1]:.1f}%)"
    r = one(f"SELECT m, AVG(late::int) FROM f_{tag} WHERE completed GROUP BY 1 ORDER BY 2 DESC")
    out["worst month"] = f"{r[0][0]} ({100 * r[0][1]:.1f}%)"
    out["best month"] = f"{r[-1][0]} ({100 * r[-1][1]:.1f}%)"
    r = one(f"SELECT origin, ROUND(100 * AVG(late::int), 1) FROM f_{tag} WHERE completed GROUP BY 1 ORDER BY 1")
    out["by airport"] = ", ".join(f"{a} {b}%" for a, b in r)
    # cascade, with and without weather
    con.execute(f"""
    CREATE OR REPLACE TABLE pairs_{tag} AS
    WITH j AS (SELECT f.tailnum, f.d, f.sched_dep_time, f.dep_time, f.flight, f.dep_delay, f.arr_delay, w.wx
               FROM f_{tag} f LEFT JOIN w_{tag} w ON w.origin = f.origin AND w.wd = f.d AND w.wh = f.h
               WHERE f.completed AND f.tailnum IS NOT NULL),
    p AS (SELECT dep_delay, wx,
                 LAG(arr_delay) OVER (PARTITION BY tailnum, d ORDER BY sched_dep_time, dep_time, flight) AS pa,
                 LAG(wx) OVER (PARTITION BY tailnum, d ORDER BY sched_dep_time, dep_time, flight) AS pw FROM j)
    SELECT (pa >= 15) AS pl, (dep_delay >= 15) AS nl, wx, pw FROM p WHERE pa IS NOT NULL AND dep_delay IS NOT NULL""")
    for label, cond in (("all pairs", "TRUE"), ("clear weather at both departures", "wx = 'clear' AND pw = 'clear'")):
        r = one(f"SELECT pl, COUNT(*), AVG(nl::int) FROM pairs_{tag} WHERE {cond} GROUP BY 1 ORDER BY 1")
        (_, n0, p0), (_, n1, p1) = r
        out[f"cascade, {label}"] = f"{100 * p1:.1f}% (n={n1:,}) vs {100 * p0:.1f}% (n={n0:,}) = {p1 / p0:.2f}x"
    return out


def airlines(tag):
    rows = one(f"""
    WITH a AS (SELECT carrier, COUNT(*) AS n, AVG(late::int) AS p, SUM(late::int) AS k
               FROM f_{tag} WHERE completed GROUP BY 1 HAVING COUNT(*) >= 1000)
    SELECT carrier, n, ROUND(100 * p, 1),
           ROUND(100 * (p + 1.96*1.96/(2*n) - 1.96*SQRT(p*(1-p)/n + 1.96*1.96/(4.0*n*n))) / (1 + 1.96*1.96/n), 1),
           ROUND(100 * (p + 1.96*1.96/(2*n) + 1.96*SQRT(p*(1-p)/n + 1.96*1.96/(4.0*n*n))) / (1 + 1.96*1.96/n), 1)
    FROM a ORDER BY p DESC""")
    return rows


load("2013", f13, w13)
load("2023", f23, w23)
m13, m23 = metrics("2013"), metrics("2023")
print(f"{'metric':42s} | {'2013':38s} | 2023")
for k in m13:
    print(f"{k:42s} | {m13[k]:38s} | {m23[k]}")
for tag in ("2013", "2023"):
    print(f"\nAirlines {tag} (1,000+ completed flights): carrier | flights | late % | 95% CI low | high")
    for r in airlines(tag):
        print(" | ".join(str(v) for v in r))
