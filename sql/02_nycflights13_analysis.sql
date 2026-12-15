-- ============================================================================
-- NYC flight delays, 2013 (nycflights13): which airlines and hours to avoid?
-- Engine: DuckDB / PostgreSQL-compatible SQL.
--
-- Data: all 336,776 flights departing EWR, JFK, LGA in 2013 (source: US BTS,
-- via the nycflights13 dataset). Load: see run_analysis.py (empty cells are NULL).
--
-- Definitions (fixed before analysing):
--   Delayed   = arrival delay >= 15 minutes (BTS standard).
--   Cancelled = proxy: no departure time recorded (dep_time IS NULL).
--   Unknown   = departed but no arrival delay (diverted or not recorded);
--               excluded from delay rates, counted in the audit.
-- Limits of this file: no cancellation flag, no delay-cause columns, one year,
-- three origin airports only.
-- ============================================================================

-- 0. LOAD (:csv_path is substituted by run_analysis.py)
DROP TABLE IF EXISTS raw_flights;
CREATE TABLE raw_flights AS
SELECT * FROM read_csv(':csv_path', header = true);

-- 1. CLEAN
DROP TABLE IF EXISTS flights;
CREATE TABLE flights AS
SELECT
    make_date(year, month, day)                       AS flight_date,
    carrier,
    CASE carrier
        WHEN '9E' THEN 'Endeavor' WHEN 'AA' THEN 'American' WHEN 'AS' THEN 'Alaska'
        WHEN 'B6' THEN 'JetBlue'  WHEN 'DL' THEN 'Delta'    WHEN 'EV' THEN 'ExpressJet'
        WHEN 'F9' THEN 'Frontier' WHEN 'FL' THEN 'AirTran'  WHEN 'HA' THEN 'Hawaiian'
        WHEN 'MQ' THEN 'Envoy'    WHEN 'OO' THEN 'SkyWest'  WHEN 'UA' THEN 'United'
        WHEN 'US' THEN 'US Airways' WHEN 'VX' THEN 'Virgin America'
        WHEN 'WN' THEN 'Southwest' WHEN 'YV' THEN 'Mesa'    ELSE carrier
    END                                               AS airline,
    flight, tailnum, origin, dest, distance,
    dep_time, sched_dep_time,
    hour                                              AS sched_dep_hour,
    dep_delay, arr_delay,
    (dep_time IS NULL)                                AS is_cancelled,
    (dep_time IS NOT NULL AND arr_delay IS NULL)      AS is_unknown,
    (arr_delay IS NOT NULL)                           AS completed,
    (arr_delay >= 15)                                 AS is_delayed
FROM (
    -- decision: drop exact duplicate legs
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY year, month, day, carrier, flight, origin, dest, sched_dep_time
        ORDER BY rownames) AS rn
    FROM raw_flights
) d
WHERE rn = 1 AND hour IS NOT NULL;

-- 1b. AUDIT (numbers for the README)
SELECT
    (SELECT COUNT(*) FROM raw_flights)                AS raw_rows,
    COUNT(*)                                          AS kept_rows,
    COUNT(*) FILTER (WHERE completed)                 AS completed,
    COUNT(*) FILTER (WHERE is_cancelled)              AS cancelled_proxy,
    COUNT(*) FILTER (WHERE is_unknown)                AS unknown_outcome,
    COUNT(*) FILTER (WHERE tailnum IS NULL)           AS missing_tailnum
FROM flights;

SELECT MIN(arr_delay) AS min_delay, MAX(arr_delay) AS max_delay,
       median(arr_delay) AS median_delay,
       quantile_cont(arr_delay, 0.99) AS p99_delay
FROM flights WHERE completed;

-- 2. BASELINE
SELECT COUNT(*) AS completed_flights,
       ROUND(100.0 * AVG(is_delayed::int), 2) AS delay_rate_pct,
       ROUND(AVG(arr_delay), 1) AS mean_arr_delay_min,
       median(arr_delay) AS median_arr_delay_min
FROM flights WHERE completed;

-- 3. AIRLINES with 95% Wilson interval
WITH per_airline AS (
    SELECT airline, COUNT(*) AS n, AVG(is_delayed::int) AS p
    FROM flights WHERE completed
    GROUP BY airline HAVING COUNT(*) >= 1000
), w AS (SELECT *, 1.96 AS z FROM per_airline)
SELECT airline, n,
       ROUND(100 * p, 2) AS delay_rate_pct,
       ROUND(100 * ((p + z*z/(2*n) - z*SQRT(p*(1-p)/n + z*z/(4*n*n))) / (1 + z*z/n)), 2) AS ci_low_pct,
       ROUND(100 * ((p + z*z/(2*n) + z*SQRT(p*(1-p)/n + z*z/(4*n*n))) / (1 + z*z/n)), 2) AS ci_high_pct,
       RANK() OVER (ORDER BY p DESC) AS worst_rank
FROM w ORDER BY delay_rate_pct DESC;

-- 4. DEPARTURE HOUR
SELECT sched_dep_hour, COUNT(*) AS flights,
       ROUND(100.0 * AVG(is_delayed::int), 2) AS delay_rate_pct,
       ROUND(AVG(arr_delay), 1) AS mean_arr_delay_min
FROM flights WHERE completed
GROUP BY sched_dep_hour ORDER BY sched_dep_hour;

-- 5. ORIGIN AIRPORT
SELECT origin, COUNT(*) AS flights,
       ROUND(100.0 * AVG(is_delayed::int), 2) AS delay_rate_pct,
       ROUND(100.0 * AVG(is_cancelled::int), 2) AS cancelled_proxy_pct
FROM flights GROUP BY origin ORDER BY delay_rate_pct DESC;

-- 6. WORST ROUTES per airline (top 2, min 300 flights)
WITH route_stats AS (
    SELECT airline, origin, dest, COUNT(*) AS flights,
           AVG(is_delayed::int) AS delay_rate
    FROM flights WHERE completed
    GROUP BY airline, origin, dest HAVING COUNT(*) >= 300
), ranked AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY airline ORDER BY delay_rate DESC) AS rn
    FROM route_stats
)
SELECT airline, origin || '-' || dest AS route, flights,
       ROUND(100 * delay_rate, 2) AS delay_rate_pct
FROM ranked WHERE rn <= 2 ORDER BY delay_rate_pct DESC LIMIT 12;

-- 7. MONTHLY TREND with 3-month rolling average
WITH monthly AS (
    SELECT date_trunc('month', flight_date) AS month, COUNT(*) AS flights,
           AVG(is_delayed::int) AS delay_rate
    FROM flights WHERE completed GROUP BY 1
)
SELECT month::date AS month, flights,
       ROUND(100 * delay_rate, 2) AS delay_rate_pct,
       ROUND(100 * AVG(delay_rate) OVER (ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2) AS rolling_3m_pct
FROM monthly ORDER BY month;

-- 8. WEEKDAY x PART OF DAY heat table
SELECT isodow(flight_date) AS iso_weekday,
       CASE WHEN sched_dep_hour < 9 THEN '1 morning (<9)'
            WHEN sched_dep_hour < 15 THEN '2 midday (9-14)'
            WHEN sched_dep_hour < 19 THEN '3 afternoon (15-18)'
            ELSE '4 evening (19+)' END AS part_of_day,
       COUNT(*) AS flights,
       ROUND(100.0 * AVG(is_delayed::int), 2) AS delay_rate_pct
FROM flights WHERE completed GROUP BY 1, 2 ORDER BY 1, 2;

-- 9. CASCADE: does a late arrival predict a late next departure by the same aircraft?
--    Same tail, same day, consecutive legs ordered by scheduled departure.
--    dep_time and flight break ties so the result is reproducible (6 tied groups).
WITH legs AS (
    SELECT tailnum, flight_date, sched_dep_time, dep_time, flight, dep_delay, arr_delay
    FROM flights WHERE completed AND tailnum IS NOT NULL
), paired AS (
    SELECT dep_delay,
           LAG(arr_delay) OVER (PARTITION BY tailnum, flight_date
                         ORDER BY sched_dep_time, dep_time, flight) AS prev_arr_delay
    FROM legs
)
SELECT (prev_arr_delay >= 15) AS prev_leg_arrived_late,
       COUNT(*) AS next_legs,
       ROUND(100.0 * AVG((dep_delay >= 15)::int), 2) AS next_dep_late_pct
FROM paired WHERE prev_arr_delay IS NOT NULL AND dep_delay IS NOT NULL
GROUP BY 1 ORDER BY 1;

-- 10. TIME-OF-DAY BUILD-UP: delay rate by hour for first flight of the day vs later
SELECT CASE WHEN sched_dep_hour <= 7 THEN 'early (<=7)' ELSE 'later (8+)' END AS slot,
       COUNT(*) AS flights,
       ROUND(100.0 * AVG(is_delayed::int), 2) AS delay_rate_pct
FROM flights WHERE completed GROUP BY 1 ORDER BY 1;

-- 11. CANCELLATIONS (proxy) by airline
SELECT airline, COUNT(*) AS scheduled,
       ROUND(100.0 * AVG(is_cancelled::int), 2) AS cancelled_proxy_pct
FROM flights GROUP BY airline HAVING COUNT(*) >= 1000
ORDER BY cancelled_proxy_pct DESC;
