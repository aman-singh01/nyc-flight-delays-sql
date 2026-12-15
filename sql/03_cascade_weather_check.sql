-- 03_cascade_weather_check.sql
-- Question: the "late in, late out" gap (62.8% vs 22.9%) might just be shared bad weather
-- hitting both flights of one aircraft. Does it survive when weather is held roughly constant?
-- Data: nycflights13 flights + weather (hourly, per NYC airport). DuckDB; PostgreSQL-compatible
-- apart from read_csv_auto, make_date and FILTER (all available in PostgreSQL 9.4+ except read_csv_auto).
-- Run:  python run_analysis.py data/nycflights13_flights.csv sql/03_cascade_weather_check.sql data/nycflights13_weather.csv

CREATE TABLE raw_flights AS SELECT * FROM read_csv_auto(':csv_path');
CREATE TABLE raw_weather AS SELECT * FROM read_csv_auto(':weather_path');

-- Flights: same cleaning rules as 02 (dedupe exact repeats, keep completed flights with a tail number)
CREATE TABLE flights AS
SELECT make_date(year, month, day) AS flight_date, carrier, flight, tailnum, origin,
       dep_time, sched_dep_time, hour AS sched_dep_hour, dep_delay, arr_delay
FROM (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY year, month, day, carrier, flight, origin, dest, sched_dep_time
        ORDER BY rownames) AS rn
    FROM raw_flights
) d
WHERE rn = 1 AND hour IS NOT NULL AND arr_delay IS NOT NULL AND tailnum IS NOT NULL;

-- Weather: one row per airport-hour; check for repeats first
SELECT COUNT(*) AS rows_, COUNT(DISTINCT (origin, year, month, day, hour)) AS distinct_airport_hours,
       COUNT(*) FILTER (WHERE visib IS NULL OR wind_speed IS NULL OR precip IS NULL) AS rows_missing_key_fields
FROM raw_weather;

CREATE TABLE weather AS
SELECT origin, make_date(year, month, day) AS wdate, hour AS whour,
       MAX(visib) AS visib, MAX(precip) AS precip, MAX(wind_speed) AS wind_speed,
       -- decision: "clear" = visibility 10 mi, no rain, wind under 15 mph; "adverse" = anything worse
       CASE WHEN MAX(visib) IS NULL OR MAX(precip) IS NULL OR MAX(wind_speed) IS NULL THEN NULL
            WHEN MAX(visib) >= 10 AND MAX(precip) = 0 AND MAX(wind_speed) < 15 THEN 'clear'
            ELSE 'adverse' END AS wx
FROM raw_weather
GROUP BY origin, make_date(year, month, day), hour;

-- Consecutive legs of the same aircraft on the same day, each with the weather at its own departure
CREATE TABLE pairs AS
WITH j AS (
    SELECT f.tailnum, f.flight_date, f.sched_dep_time, f.dep_time, f.flight, f.carrier,
           f.dep_delay, f.arr_delay, w.wx
    FROM flights f
    LEFT JOIN weather w
      ON w.origin = f.origin AND w.wdate = f.flight_date AND w.whour = f.sched_dep_hour
), p AS (
    SELECT carrier, dep_delay, wx,
           LAG(arr_delay) OVER (PARTITION BY tailnum, flight_date
                                ORDER BY sched_dep_time, dep_time, flight) AS prev_arr_delay,
           LAG(wx)        OVER (PARTITION BY tailnum, flight_date
                                ORDER BY sched_dep_time, dep_time, flight) AS prev_wx
    FROM j
)
SELECT carrier, wx, prev_wx,
       (prev_arr_delay >= 15) AS prev_late,
       (dep_delay >= 15)      AS next_late
FROM p
WHERE prev_arr_delay IS NOT NULL AND dep_delay IS NOT NULL;

-- A. Reproduce the headline (must match 02: 14,847 / 64,121 and 62.8% / 22.9%)
SELECT prev_late AS prev_leg_arrived_late, COUNT(*) AS next_legs,
       ROUND(100.0 * AVG(next_late::int), 2) AS next_dep_late_pct
FROM pairs GROUP BY 1 ORDER BY 1;

-- B. How many pairs have usable weather at both departures
SELECT COUNT(*) AS pairs_total,
       COUNT(*) FILTER (WHERE wx IS NOT NULL AND prev_wx IS NOT NULL) AS pairs_with_weather
FROM pairs;

-- C. The test: cascade gap inside each weather stratum (weather at BOTH departures)
SELECT COALESCE(prev_wx,'?') || ' -> ' || COALESCE(wx,'?') AS weather_prev_to_next,
       prev_late AS prev_leg_arrived_late, COUNT(*) AS next_legs,
       ROUND(100.0 * AVG(next_late::int), 2) AS next_dep_late_pct
FROM pairs WHERE wx IS NOT NULL AND prev_wx IS NOT NULL
GROUP BY 1, 2 ORDER BY 1, 2;

-- D. Clear-weather-only gap with a Wilson 95% interval on each side
WITH s AS (
    SELECT prev_late, COUNT(*) AS n, AVG(next_late::int) AS p
    FROM pairs WHERE wx = 'clear' AND prev_wx = 'clear' GROUP BY 1
)
SELECT prev_late AS prev_leg_arrived_late, n,
       ROUND(100 * p, 2) AS pct,
       ROUND(100 * (p + 1.96*1.96/(2*n) - 1.96*SQRT(p*(1-p)/n + 1.96*1.96/(4.0*n*n))) / (1 + 1.96*1.96/n), 2) AS ci_low,
       ROUND(100 * (p + 1.96*1.96/(2*n) + 1.96*SQRT(p*(1-p)/n + 1.96*1.96/(4.0*n*n))) / (1 + 1.96*1.96/n), 2) AS ci_high
FROM s ORDER BY 1;

-- E. Same clear-weather test by airline (carriers with at least 300 clear-weather pairs on each side)
WITH s AS (
    SELECT carrier,
           COUNT(*) FILTER (WHERE prev_late) AS n_late,
           COUNT(*) FILTER (WHERE NOT prev_late) AS n_ok,
           100.0 * AVG(next_late::int) FILTER (WHERE prev_late) AS late_pct,
           100.0 * AVG(next_late::int) FILTER (WHERE NOT prev_late) AS ok_pct
    FROM pairs WHERE wx = 'clear' AND prev_wx = 'clear' GROUP BY carrier
)
SELECT carrier, n_late, n_ok, ROUND(late_pct, 1) AS next_late_pct_if_prev_late,
       ROUND(ok_pct, 1) AS next_late_pct_if_prev_ok, ROUND(late_pct / ok_pct, 2) AS ratio
FROM s WHERE n_late >= 300 AND n_ok >= 300 ORDER BY ratio DESC;
