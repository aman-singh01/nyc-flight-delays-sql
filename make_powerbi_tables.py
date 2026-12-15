"""Export small, dashboard-ready CSV tables for Power BI into powerbi/data/.

Usage:  python make_powerbi_tables.py data/nycflights13_flights.csv
Needs:  pip install duckdb
Every table is computed from the raw CSV with the same definitions as the SQL:
delayed = arrival delay >= 15 min; rates use flights with a recorded arrival.
"""
import os
import sys

import duckdb

csv = sys.argv[1].replace("\\", "/")
out = "powerbi/data"
os.makedirs(out, exist_ok=True)
con = duckdb.connect()

con.execute(f"""
CREATE TABLE f AS
SELECT make_date(year, month, day) AS flight_date, carrier,
       CASE carrier WHEN '9E' THEN 'Endeavor' WHEN 'AA' THEN 'American' WHEN 'AS' THEN 'Alaska'
         WHEN 'B6' THEN 'JetBlue' WHEN 'DL' THEN 'Delta' WHEN 'EV' THEN 'ExpressJet'
         WHEN 'F9' THEN 'Frontier' WHEN 'FL' THEN 'AirTran' WHEN 'HA' THEN 'Hawaiian'
         WHEN 'MQ' THEN 'Envoy' WHEN 'OO' THEN 'SkyWest' WHEN 'UA' THEN 'United'
         WHEN 'US' THEN 'US Airways' WHEN 'VX' THEN 'Virgin America'
         WHEN 'WN' THEN 'Southwest' WHEN 'YV' THEN 'Mesa' ELSE carrier END AS airline,
       origin, dest, tailnum, flight, dep_time, sched_dep_time, hour AS sched_dep_hour,
       dep_delay, arr_delay,
       (dep_time IS NULL) AS is_cancelled,
       (arr_delay IS NOT NULL) AS completed,
       (arr_delay >= 15) AS is_delayed
FROM read_csv('{csv}', header=true)
""")


def save(name, sql):
    con.execute(f"COPY ({sql}) TO '{out}/{name}.csv' (HEADER, DELIMITER ',')")
    n = con.execute(f"SELECT COUNT(*) FROM ({sql})").fetchone()[0]
    print(f"{name}.csv  {n} rows")


# 1. Airline summary with Wilson interval (fractions 0-1 so Power BI formats as %)
save("airline_summary", """
WITH a AS (
  SELECT airline, COUNT(*) FILTER (WHERE completed) AS flights,
         SUM(is_delayed::int) AS delayed,
         COUNT(*) AS scheduled, SUM(is_cancelled::int) AS cancelled
  FROM f GROUP BY airline HAVING COUNT(*) FILTER (WHERE completed) >= 1000
), w AS (SELECT *, delayed::double / flights AS p, 1.96 AS z FROM a)
SELECT airline, flights, delayed, p AS delay_rate,
  (p + z*z/(2*flights) - z*sqrt(p*(1-p)/flights + z*z/(4*flights*flights))) / (1 + z*z/flights) AS ci_low,
  (p + z*z/(2*flights) + z*sqrt(p*(1-p)/flights + z*z/(4*flights*flights))) / (1 + z*z/flights) AS ci_high,
  cancelled::double / scheduled AS cancelled_proxy_rate
FROM w ORDER BY delay_rate DESC""")

# 2. Hour of day
save("hour_summary", """
SELECT sched_dep_hour AS hour, COUNT(*) AS flights,
       AVG(is_delayed::int) AS delay_rate
FROM f WHERE completed GROUP BY 1 ORDER BY 1""")

# 3. Weekday x part of day (heatmap)
save("weekday_part_of_day", """
SELECT isodow(flight_date) AS iso_weekday,
       strftime(flight_date, '%A') AS weekday,
       CASE WHEN sched_dep_hour < 9 THEN '1 Morning (before 9)'
            WHEN sched_dep_hour < 15 THEN '2 Midday (9-14)'
            WHEN sched_dep_hour < 19 THEN '3 Afternoon (15-18)'
            ELSE '4 Evening (19+)' END AS part_of_day,
       COUNT(*) AS flights, AVG(is_delayed::int) AS delay_rate
FROM f WHERE completed GROUP BY 1, 2, 3 ORDER BY 1, 3""")

# 4. Monthly trend
save("monthly", """
SELECT date_trunc('month', flight_date)::date AS month, COUNT(*) AS flights,
       AVG(is_delayed::int) AS delay_rate
FROM f WHERE completed GROUP BY 1 ORDER BY 1""")

# 5. Origin airport
save("origin_summary", """
SELECT origin, COUNT(*) FILTER (WHERE completed) AS flights,
       AVG(is_delayed::int) FILTER (WHERE completed) AS delay_rate,
       AVG(is_cancelled::int) AS cancelled_proxy_rate
FROM f GROUP BY origin ORDER BY delay_rate DESC""")

# 6. Cascade: late inbound leg -> late next departure (same tail, same day)
save("cascade", """
WITH legs AS (SELECT tailnum, flight_date, sched_dep_time, dep_time, flight, dep_delay, arr_delay
              FROM f WHERE completed AND tailnum IS NOT NULL),
p AS (SELECT dep_delay, LAG(arr_delay) OVER (
        PARTITION BY tailnum, flight_date ORDER BY sched_dep_time, dep_time, flight) AS prev_arr FROM legs)
SELECT CASE WHEN prev_arr >= 15 THEN 'Previous leg arrived 15+ min late'
            ELSE 'Previous leg on time' END AS previous_leg,
       COUNT(*) AS next_legs, AVG((dep_delay >= 15)::int) AS next_departure_late_rate
FROM p WHERE prev_arr IS NOT NULL AND dep_delay IS NOT NULL
GROUP BY 1 ORDER BY 1""")

# 6b. Same cascade split by the ORIGIN of the next departure (counts, so Power BI can filter it
#     with the origin slicer and compute the rate as a measure)
save("cascade_by_origin", """
WITH legs AS (SELECT tailnum, flight_date, sched_dep_time, dep_time, flight, origin, dep_delay, arr_delay
              FROM f WHERE completed AND tailnum IS NOT NULL),
p AS (SELECT origin, dep_delay, LAG(arr_delay) OVER (
        PARTITION BY tailnum, flight_date ORDER BY sched_dep_time, dep_time, flight) AS prev_arr FROM legs)
SELECT origin,
       CASE WHEN prev_arr >= 15 THEN 'Previous leg arrived 15+ min late'
            ELSE 'Previous leg on time' END AS previous_leg,
       COUNT(*) AS next_legs, SUM((dep_delay >= 15)::int) AS next_late
FROM p WHERE prev_arr IS NOT NULL AND dep_delay IS NOT NULL
GROUP BY 1, 2 ORDER BY 1, 2""")

# 7. Overall KPIs (one row)
save("kpis", """
SELECT COUNT(*) FILTER (WHERE completed) AS completed_flights,
       AVG(is_delayed::int) FILTER (WHERE completed) AS delay_rate,
       median(arr_delay) AS median_arrival_delay_min,
       AVG(is_cancelled::int) AS cancelled_proxy_rate
FROM f""")

# 8. One fact table for slicers: counts only, so rates are DAX measures.
#    Grain: airline x origin x month x weekday x hour (completed flights only).
save("delay_facts", """
SELECT airline, origin,
       month(flight_date) AS month_num,
       strftime(flight_date, '%b') AS month_name,
       isodow(flight_date) AS iso_weekday,
       strftime(flight_date, '%a') AS weekday,
       sched_dep_hour AS hour,
       COUNT(*) AS flights, SUM(is_delayed::int) AS delayed
FROM f WHERE completed
GROUP BY ALL ORDER BY 1, 2, 3, 5, 7""")
