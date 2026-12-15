"""Build docs/index.html: a self-contained interactive dashboard (no Power BI needed), 2013 and 2023.

Usage:  python make_web_dashboard.py
Reads:  web/model_coefs.json (from model_delay.py), data/nycflights13_flights.csv, data/nycflights13_weather.csv,
        data/nycflights23_flights.csv, data/nycflights23_weather.csv  (see README for where they come from),
        web/template.html
Writes: docs/index.html  (open it in any browser, or serve docs/ with GitHub Pages)
Needs:  pip install duckdb
Definitions match sql/02 and sql/03: delayed = arrival delay >= 15 min; only flights with a recorded
arrival count; exact duplicate legs dropped; "clear" = visibility 10 mi, no rain, wind under 15 mph.
"""
import json

import duckdb

NAMES = {"9E": "Endeavor", "AA": "American", "AS": "Alaska", "B6": "JetBlue", "DL": "Delta", "EV": "ExpressJet",
         "F9": "Frontier", "FL": "AirTran", "G4": "Allegiant", "HA": "Hawaiian", "MQ": "Envoy", "NK": "Spirit",
         "OO": "SkyWest", "UA": "United", "US": "US Airways", "VX": "Virgin America", "WN": "Southwest",
         "YV": "Mesa", "YX": "Republic"}
con = duckdb.connect()
con.execute("CREATE TABLE names(c VARCHAR, n VARCHAR)")
con.executemany("INSERT INTO names VALUES (?, ?)", list(NAMES.items()))


def rows(sql):
    cur = con.execute(sql)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, [v if isinstance(v, str) else (float(v) if isinstance(v, float) else int(v)) for v in r]))
            for r in cur.fetchall()]


def build(tag, flights, weather):
    con.execute(f"""CREATE TABLE f_{tag} AS
    SELECT carrier, flight, tailnum, origin, dep_time, sched_dep_time, CAST(hour AS INT) AS h, month AS m,
           dep_delay, arr_delay, make_date(year, month, day) AS d, isodow(make_date(year, month, day)) AS w,
           (arr_delay >= 15)::INT AS late
    FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY year, month, day, carrier, flight, origin, dest,
                                       sched_dep_time ORDER BY rownames) AS rn
          FROM read_csv_auto('{flights}'))
    WHERE rn = 1 AND hour IS NOT NULL AND arr_delay IS NOT NULL""")
    con.execute(f"""CREATE TABLE w_{tag} AS
    SELECT origin, make_date(year, month, day) AS wd, CAST(hour AS INT) AS wh,
           CASE WHEN MAX(visib) IS NULL OR MAX(precip) IS NULL OR MAX(wind_speed) IS NULL THEN NULL
                WHEN MAX(visib) >= 10 AND MAX(precip) = 0 AND MAX(wind_speed) < 15 THEN 'clear'
                ELSE 'adverse' END AS wx
    FROM read_csv_auto('{weather}') GROUP BY 1, 2, 3""")
    con.execute(f"""CREATE TABLE p_{tag} AS
    WITH j AS (SELECT f.tailnum, f.d, f.sched_dep_time, f.dep_time, f.flight, f.origin, f.dep_delay, f.arr_delay, w.wx
               FROM f_{tag} f LEFT JOIN w_{tag} w ON w.origin = f.origin AND w.wd = f.d AND w.wh = f.h
               WHERE f.tailnum IS NOT NULL),
    q AS (SELECT origin, dep_delay, wx,
                 LAG(arr_delay) OVER (PARTITION BY tailnum, d ORDER BY sched_dep_time, dep_time, flight) AS pa,
                 LAG(wx) OVER (PARTITION BY tailnum, d ORDER BY sched_dep_time, dep_time, flight) AS pw FROM j)
    SELECT origin, (pa >= 15)::INT AS pl, (dep_delay >= 15)::INT AS nl, wx, pw
    FROM q WHERE pa IS NOT NULL AND dep_delay IS NOT NULL""")
    t = f"f_{tag}"
    out = {
        "air": rows(f"SELECT COALESCE(n.n, carrier) AS a, origin AS o, COUNT(*) AS f, SUM(late) AS d "
                    f"FROM {t} LEFT JOIN names n ON n.c = carrier GROUP BY 1, 2"),
        "hour": rows(f"SELECT h, origin AS o, COUNT(*) AS f, SUM(late) AS d FROM {t} GROUP BY 1, 2"),
        "cell": rows(f"SELECT carrier AS c, origin AS o, h, COUNT(*) AS f, SUM(late) AS d FROM {t} GROUP BY 1, 2, 3"),
        "mon": rows(f"SELECT m, origin AS o, COUNT(*) AS f, SUM(late) AS d FROM {t} GROUP BY 1, 2"),
        "heat": rows(f"SELECT w, h, origin AS o, COUNT(*) AS f, SUM(late) AS d FROM {t} GROUP BY 1, 2, 3"),
        "cas": rows(f"SELECT origin AS o, CASE WHEN pl = 1 THEN 'late' ELSE 'ok' END AS p, COUNT(*) AS n, "
                    f"SUM(nl) AS l FROM p_{tag} GROUP BY 1, 2"),
    }
    wx = []
    for pw, nx in (("clear", "clear"), ("clear", "adverse"), ("adverse", "clear"), ("adverse", "adverse")):
        r = {k: v for k, v in rows(f"""SELECT SUM(pl) AS nl, SUM(1 - pl) AS nk,
              SUM(nl * pl) * 1.0 / SUM(pl) AS late, SUM(nl * (1 - pl)) * 1.0 / SUM(1 - pl) AS ok
              FROM p_{tag} WHERE pw = '{pw}' AND wx = '{nx}'""")[0].items()}
        wx.append({"name": f"{pw} → {nx}", "late": round(r["late"], 8), "ok": round(r["ok"], 8),
                   "nl": int(r["nl"]), "nk": int(r["nk"])})
    out["wx"] = wx
    return out


data = {"2013": build("2013", "data/nycflights13_flights.csv", "data/nycflights13_weather.csv"),
        "2023": build("2023", "data/nycflights23_flights.csv", "data/nycflights23_weather.csv")}

# sanity: must match the SQL analyses (results.txt, results_weather.txt, results_compare_years.txt)
for y, (flights, rate, late_n) in {"2013": (327346, 24.47, 14847), "2023": (422818, 21.27, 16974)}.items():
    f = sum(r["f"] for r in data[y]["hour"])
    d = sum(r["d"] for r in data[y]["hour"])
    assert f == flights, (y, f)
    assert round(100 * d / f, 2) == rate, (y, d / f)
    assert sum(r["n"] for r in data[y]["cas"] if r["p"] == "late") == late_n, y
w13 = {r["name"]: r for r in data["2013"]["wx"]}
assert round(100 * w13["clear → clear"]["late"], 2) == 56.86 and round(100 * w13["clear → clear"]["ok"], 2) == 18.09

data["names"] = NAMES
for y in ("2013", "2023"):  # every flight lands in exactly one origin x airline x hour cell
    assert sum(r["f"] for r in data[y]["cell"]) == sum(r["f"] for r in data[y]["hour"]), y
try:
    model = open("web/model_coefs.json", encoding="utf-8").read()  # written by model_delay.py
except FileNotFoundError:
    raise SystemExit("web/model_coefs.json is missing: run model_delay.py first")
html = (open("web/template.html", encoding="utf-8").read()
        .replace("/*DATA*/", json.dumps(data, separators=(",", ":"))).replace("/*MODEL*/", model))
open("docs/index.html", "w", encoding="utf-8").write(html)
print("wrote docs/index.html", len(html), "bytes; totals match the SQL for both years")
