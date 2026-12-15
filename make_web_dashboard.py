"""Build docs/index.html: a self-contained interactive dashboard (no Power BI needed).

Usage:  python make_web_dashboard.py
Reads:  powerbi/data/delay_facts.csv, powerbi/data/cascade_by_origin.csv, web/template.html
Writes: docs/index.html  (open it in any browser, or serve docs/ with GitHub Pages)
Needs:  pip install duckdb
"""
import json

import duckdb

con = duckdb.connect()
con.execute("CREATE VIEW f AS SELECT * FROM read_csv('powerbi/data/delay_facts.csv', header=true)")


def rows(sql):
    cur = con.execute(sql)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, [v if isinstance(v, str) else int(v) for v in r])) for r in cur.fetchall()]


data = {
    "air": rows("SELECT airline AS a, origin AS o, SUM(flights) AS f, SUM(delayed) AS d FROM f GROUP BY 1, 2"),
    "hour": rows("SELECT hour AS h, origin AS o, SUM(flights) AS f, SUM(delayed) AS d FROM f GROUP BY 1, 2"),
    "mon": rows("SELECT month_num AS m, origin AS o, SUM(flights) AS f, SUM(delayed) AS d FROM f GROUP BY 1, 2"),
    "heat": rows("SELECT iso_weekday AS w, hour AS h, origin AS o, SUM(flights) AS f, SUM(delayed) AS d FROM f GROUP BY 1, 2, 3"),
    "cas": rows("""SELECT origin AS o, CASE WHEN previous_leg LIKE '%late' THEN 'late' ELSE 'ok' END AS p,
                          next_legs AS n, next_late AS l
                   FROM read_csv('powerbi/data/cascade_by_origin.csv', header=true)"""),
    # From results_weather.txt (sql/03_cascade_weather_check.sql), weather at previous -> next departure.
    # late = next departure late rate after a late arrival; ok = after an on-time arrival (fractions), n = pairs.
    "wx": [
        {"name": "clear → clear", "late": 0.5686, "ok": 0.1809, "nl": 6389, "nk": 34637},
        {"name": "clear → adverse", "late": 0.6264, "ok": 0.2555, "nl": 1895, "nk": 8987},
        {"name": "adverse → clear", "late": 0.6725, "ok": 0.2622, "nl": 2666, "nk": 8701},
        {"name": "adverse → adverse", "late": 0.7014, "ok": 0.3298, "nl": 3748, "nk": 11395},
    ],
}
# sanity: totals must match the SQL analysis
tot_f = sum(r["f"] for r in data["hour"])
tot_d = sum(r["d"] for r in data["hour"])
assert tot_f == 327346, tot_f
assert round(100 * tot_d / tot_f, 2) == 24.47, tot_d / tot_f
assert sum(r["n"] for r in data["cas"] if r["p"] == "late") == 14847

html = open("web/template.html", encoding="utf-8").read().replace("/*DATA*/", json.dumps(data, separators=(",", ":")))
open("docs/index.html", "w", encoding="utf-8").write(html)
print("wrote docs/index.html", len(html), "bytes; totals OK:", tot_f, round(100 * tot_d / tot_f, 2))
