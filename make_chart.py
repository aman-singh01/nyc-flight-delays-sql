"""Build docs/delay_findings.png from the raw CSV (numbers are computed, not typed).

Usage:  python make_chart.py data/nycflights13_flights.csv
Needs:  pip install duckdb matplotlib
"""
import math
import sys

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

csv = sys.argv[1].replace("\\", "/")
con = duckdb.connect()
con.execute(f"CREATE TABLE f AS SELECT * FROM read_csv('{csv}', header=true)")

# Hour of day: delay rate among completed flights (arrival delay recorded)
hours = con.execute("""
    SELECT hour, AVG((arr_delay >= 15)::int) * 100
    FROM f WHERE arr_delay IS NOT NULL GROUP BY hour ORDER BY hour""").fetchall()

# Cascade: same aircraft, same day, consecutive legs
casc = con.execute("""
    WITH legs AS (
        SELECT tailnum, year, month, day, sched_dep_time, dep_time, flight, dep_delay, arr_delay
        FROM f WHERE arr_delay IS NOT NULL AND tailnum IS NOT NULL),
    p AS (
        SELECT dep_delay, LAG(arr_delay) OVER (
            PARTITION BY tailnum, year, month, day ORDER BY sched_dep_time, dep_time, flight) AS prev_arr
        FROM legs)
    SELECT (prev_arr >= 15) AS late_prev, COUNT(*), AVG((dep_delay >= 15)::int) * 100
    FROM p WHERE prev_arr IS NOT NULL AND dep_delay IS NOT NULL
    GROUP BY 1 ORDER BY 1""").fetchall()

# Airlines: delay rate with 95% Wilson interval
names = {"9E": "Endeavor", "AA": "American", "AS": "Alaska", "B6": "JetBlue", "DL": "Delta",
         "EV": "ExpressJet", "F9": "Frontier", "FL": "AirTran", "HA": "Hawaiian", "MQ": "Envoy",
         "OO": "SkyWest", "UA": "United", "US": "US Airways", "VX": "Virgin America",
         "WN": "Southwest", "YV": "Mesa"}
air = con.execute("""
    SELECT carrier, COUNT(*), AVG((arr_delay >= 15)::int)
    FROM f WHERE arr_delay IS NOT NULL GROUP BY carrier HAVING COUNT(*) >= 1000""").fetchall()
rows = []
z = 1.96
for c, n, p in air:
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    lo = (p + z * z / (2 * n) - half) / (1 + z * z / n)
    hi = (p + z * z / (2 * n) + half) / (1 + z * z / n)
    rows.append((names.get(c, c), 100 * p, 100 * lo, 100 * hi))
rows.sort(key=lambda r: r[1])

total = con.execute("SELECT COUNT(*), AVG((arr_delay>=15)::int)*100 FROM f WHERE arr_delay IS NOT NULL").fetchone()

BLUE, GREY, ORANGE = "#1F5FA8", "#8A8F98", "#C2410C"
fig, ax = plt.subplots(1, 3, figsize=(15, 5), gridspec_kw={"width_ratios": [1.25, 0.8, 1.1]})

# Panel 1: hour
h, r = zip(*hours)
ax[0].bar(h, r, color=[BLUE if x <= 7 else GREY for x in h], width=0.75)
ax[0].set_xticks(range(5, 24, 2))
ax[0].set_xlabel("Scheduled departure hour")
ax[0].set_ylabel("% of flights arriving 15+ min late")
ax[0].set_title("Delays build up through the day", loc="left", fontweight="bold", fontsize=11)
ax[0].text(0.02, 0.95, "Before 8am: blue", transform=ax[0].transAxes, color=BLUE, fontsize=9, va="top")

# Panel 2: cascade
labels = ["Previous leg\narrived on time", "Previous leg\narrived 15+ min late"]
vals = [casc[0][2], casc[1][2]]
ax[1].bar(labels, vals, color=[GREY, ORANGE], width=0.55)
for i, (v, c) in enumerate(zip(vals, casc)):
    ax[1].text(i, v + 1.2, f"{v:.1f}%\n(n = {c[1]:,})", ha="center", fontsize=10)
ax[1].set_ylim(0, 80)
ax[1].set_ylabel("% of next departures 15+ min late")
ax[1].set_title("Late in, late out", loc="left", fontweight="bold", fontsize=11)

# Panel 3: airlines with intervals
ys = range(len(rows))
for y, (nm, v, lo, hi) in zip(ys, rows):
    ax[2].plot([lo, hi], [y, y], color=BLUE, lw=2.5, solid_capstyle="round")
    ax[2].plot(v, y, "o", color=BLUE, ms=6)
ax[2].set_yticks(list(ys))
ax[2].set_yticklabels([r_[0] for r_ in rows], fontsize=9)
ax[2].axvline(total[1], color="#999", ls="--", lw=1)
ax[2].text(total[1] + 0.3, 0.1, f"all: {total[1]:.1f}%", fontsize=8, color="#666")
ax[2].set_xlabel("% delayed (95% interval)")
ax[2].set_title("Airlines differ, within limits", loc="left", fontweight="bold", fontsize=11)

for a in ax:
    for s in ("top", "right"):
        a.spines[s].set_visible(False)

fig.suptitle(f"NYC flights, 2013: {total[0]:,} flights with a recorded arrival", x=0.01, ha="left", fontsize=13, fontweight="bold")
fig.text(0.01, 0.01, "Delayed = arrival 15+ min late. Source: nycflights13 (US BTS). Observational: airlines fly different routes and times.",
         fontsize=8, color="#555")
fig.tight_layout(rect=(0, 0.04, 1, 0.94))
import os
os.makedirs("docs", exist_ok=True)
fig.savefig("docs/delay_findings.png", dpi=150)
print("saved docs/delay_findings.png")
