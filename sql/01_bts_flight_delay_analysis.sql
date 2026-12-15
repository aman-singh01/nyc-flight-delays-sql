-- ============================================================================
-- BTS On-Time Performance: flight delay analysis (PostgreSQL)
--
-- Business question:
--   Which airlines, airports and departure hours have the worst on-time
--   performance, how sure are we, and when should a traveller avoid booking?
--
-- Definitions (fix these BEFORE analysing and state them in your write-up):
--   Delayed   = arrival delay >= 15 minutes (BTS's own "ArrDel15" standard)
--   On time   = completed flight (not cancelled, not diverted) with delay < 15
--   Cancelled and diverted flights are reported separately, never mixed
--   into the delay rate.
--
-- DATA: download "Reporting Carrier On-Time Performance" from
--   https://www.transtats.bts.gov (Aviation > On-Time > Reporting Carrier
--   On-Time Performance (1987-present) > Download). Pick one year, at least
--   these fields: Year, Month, DayofMonth, FlightDate, Reporting_Airline,
--   Tail_Number, Flight_Number_Reporting_Airline, Origin, Dest, CRSDepTime,
--   DepTime, DepDelay, CRSArrTime, ArrTime, ArrDelay, ArrDel15, Cancelled,
--   CancellationCode, Diverted, Distance, CarrierDelay, WeatherDelay,
--   NASDelay, SecurityDelay, LateAircraftDelay.
--   NOTE: BTS exports sometimes differ in column names/casing, so check your
--   CSV header and adjust the staging table below to match.
-- ============================================================================


-- ----------------------------------------------------------------------------
-- 0. STAGING: load everything as text so a bad value never aborts the load
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS stg_ontime;
CREATE TABLE stg_ontime (
    flight_date        text,
    reporting_airline  text,
    tail_number        text,
    flight_number      text,
    origin             text,
    dest               text,
    crs_dep_time       text,   -- hhmm, e.g. '0905'
    dep_delay          text,
    crs_arr_time       text,
    arr_delay          text,
    arr_del15          text,
    cancelled          text,
    cancellation_code  text,
    diverted           text,
    distance           text,
    carrier_delay      text,
    weather_delay      text,
    nas_delay          text,
    security_delay     text,
    late_aircraft_delay text
);

-- Column ORDER must match your CSV. Run from psql:
-- \copy stg_ontime FROM 'ontime_2023.csv' WITH (FORMAT csv, HEADER true)

-- Raw row count: write this number down, you will reconcile it later.
SELECT COUNT(*) AS raw_rows FROM stg_ontime;


-- ----------------------------------------------------------------------------
-- 1. CLEAN: typed table + documented decisions
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS flights;
CREATE TABLE flights AS
SELECT
    NULLIF(flight_date, '')::date                          AS flight_date,
    reporting_airline                                      AS airline,
    NULLIF(TRIM(tail_number), '')                          AS tail_number,
    UPPER(TRIM(origin))                                    AS origin,
    UPPER(TRIM(dest))                                      AS dest,
    -- 'hhmm' text -> hour 0-23. BTS uses 2400 for midnight, so fold it to 0.
    (FLOOR(NULLIF(crs_dep_time, '')::int / 100.0)::int) % 24 AS sched_dep_hour,
    NULLIF(dep_delay, '')::numeric                         AS dep_delay_min,
    NULLIF(arr_delay, '')::numeric                         AS arr_delay_min,
    COALESCE(NULLIF(cancelled, '')::numeric, 0)::int       AS is_cancelled,
    COALESCE(NULLIF(diverted, '')::numeric, 0)::int        AS is_diverted,
    NULLIF(cancellation_code, '')                          AS cancellation_code,
    NULLIF(distance, '')::numeric                          AS distance_mi,
    COALESCE(NULLIF(carrier_delay, '')::numeric, 0)        AS carrier_delay_min,
    COALESCE(NULLIF(weather_delay, '')::numeric, 0)        AS weather_delay_min,
    COALESCE(NULLIF(nas_delay, '')::numeric, 0)            AS nas_delay_min,
    COALESCE(NULLIF(security_delay, '')::numeric, 0)       AS security_delay_min,
    COALESCE(NULLIF(late_aircraft_delay, '')::numeric, 0)  AS late_aircraft_delay_min
FROM (
    -- decision 2: drop exact duplicate legs (same date, airline, flight number,
    -- route and scheduled time), keeping one copy
    SELECT *,
           ROW_NUMBER() OVER (
               PARTITION BY flight_date, reporting_airline, flight_number,
                            origin, dest, crs_dep_time
               ORDER BY flight_date) AS rn
    FROM stg_ontime
) dedup
WHERE rn = 1
  AND NULLIF(flight_date, '') IS NOT NULL;      -- decision 1: drop rows with no date

-- Derived flag used everywhere below. A flight only counts toward delay rate
-- if it actually completed and has an arrival delay.
ALTER TABLE flights ADD COLUMN completed boolean;
UPDATE flights
SET completed = (is_cancelled = 0 AND is_diverted = 0 AND arr_delay_min IS NOT NULL);

ALTER TABLE flights ADD COLUMN is_delayed boolean;
UPDATE flights SET is_delayed = (arr_delay_min >= 15) WHERE completed;

CREATE INDEX idx_flights_airline ON flights(airline);
CREATE INDEX idx_flights_origin  ON flights(origin);
CREATE INDEX idx_flights_date    ON flights(flight_date);

-- ----------------------------------------------------------------------------
-- 1b. DATA-QUALITY AUDIT: put these numbers in your README ("what I cleaned")
-- ----------------------------------------------------------------------------
-- Rows kept vs raw (reconcile with raw_rows above)
SELECT
    (SELECT COUNT(*) FROM stg_ontime)                          AS raw_rows,
    COUNT(*)                                                   AS kept_rows,
    COUNT(*) FILTER (WHERE completed)                          AS completed_flights,
    COUNT(*) FILTER (WHERE is_cancelled = 1)                   AS cancelled,
    COUNT(*) FILTER (WHERE is_diverted = 1)                    AS diverted,
    COUNT(*) FILTER (WHERE NOT completed AND is_cancelled = 0
                     AND is_diverted = 0)                      AS missing_arrival_delay
FROM flights;

-- Duplicate check on the natural key
SELECT flight_date, airline, tail_number, origin, dest, sched_dep_hour, COUNT(*) AS n
FROM flights
GROUP BY 1,2,3,4,5,6
HAVING COUNT(*) > 1
ORDER BY n DESC
LIMIT 20;

-- Implausible values (look first, then decide; do not silently delete)
SELECT MIN(arr_delay_min) AS min_delay, MAX(arr_delay_min) AS max_delay,
       PERCENTILE_CONT(0.5)  WITHIN GROUP (ORDER BY arr_delay_min) AS median,
       PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY arr_delay_min) AS p99
FROM flights WHERE completed;


-- ----------------------------------------------------------------------------
-- 2. HEADLINE: network-wide numbers (the baseline everything is compared to)
-- ----------------------------------------------------------------------------
SELECT
    COUNT(*)                                          AS completed_flights,
    ROUND(100.0 * AVG(is_delayed::int), 2)            AS delay_rate_pct,
    ROUND(AVG(arr_delay_min), 1)                      AS mean_arr_delay_min,
    ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY arr_delay_min)::numeric, 1)
                                                      AS median_arr_delay_min
FROM flights
WHERE completed;


-- ----------------------------------------------------------------------------
-- 3. AIRLINES: delay rate WITH a 95% Wilson confidence interval
--    (CTE + aggregate; the interval is what separates this from a basic chart)
-- ----------------------------------------------------------------------------
WITH per_airline AS (
    SELECT airline,
           COUNT(*)                         AS n,
           SUM(is_delayed::int)             AS delayed,
           AVG(is_delayed::int)::numeric    AS p
    FROM flights
    WHERE completed
    GROUP BY airline
    HAVING COUNT(*) >= 1000                 -- ignore tiny samples
),
wilson AS (
    SELECT airline, n, delayed, p,
           1.96 AS z
    FROM per_airline
)
SELECT
    airline,
    n,
    ROUND(100 * p, 2)                                                            AS delay_rate_pct,
    ROUND(100 * ((p + z*z/(2*n) - z*SQRT(p*(1-p)/n + z*z/(4*n*n))) / (1 + z*z/n)), 2) AS ci_low_pct,
    ROUND(100 * ((p + z*z/(2*n) + z*SQRT(p*(1-p)/n + z*z/(4*n*n))) / (1 + z*z/n)), 2) AS ci_high_pct,
    RANK() OVER (ORDER BY p DESC)                                                AS worst_rank
FROM wilson
ORDER BY delay_rate_pct DESC;
-- Interpretation rule: two airlines are only "really different" when their
-- intervals do not overlap. Say so in the write-up.


-- ----------------------------------------------------------------------------
-- 4. DEPARTURE HOUR: when do delays build up during the day?
--    (feeds the Power BI heatmap: hour x weekday)
-- ----------------------------------------------------------------------------
SELECT
    sched_dep_hour,
    COUNT(*)                                       AS flights,
    ROUND(100.0 * AVG(is_delayed::int), 2)         AS delay_rate_pct,
    ROUND(AVG(arr_delay_min), 1)                   AS mean_arr_delay_min
FROM flights
WHERE completed
GROUP BY sched_dep_hour
ORDER BY sched_dep_hour;

-- Heatmap table: hour x day of week
SELECT
    EXTRACT(ISODOW FROM flight_date)::int          AS iso_weekday,   -- 1=Mon
    sched_dep_hour,
    COUNT(*)                                       AS flights,
    ROUND(100.0 * AVG(is_delayed::int), 2)         AS delay_rate_pct
FROM flights
WHERE completed
GROUP BY 1, 2
ORDER BY 1, 2;


-- ----------------------------------------------------------------------------
-- 5. AIRPORTS: worst origins, compared with the network average
--    (window function for the gap; minimum volume filter)
-- ----------------------------------------------------------------------------
WITH airport_stats AS (
    SELECT origin,
           COUNT(*)                            AS flights,
           AVG(is_delayed::int)::numeric       AS delay_rate
    FROM flights
    WHERE completed
    GROUP BY origin
    HAVING COUNT(*) >= 5000
)
SELECT
    origin,
    flights,
    ROUND(100 * delay_rate, 2)                                       AS delay_rate_pct,
    ROUND(100 * (delay_rate - AVG(delay_rate) OVER ()), 2)           AS pts_vs_avg_airport,
    NTILE(4) OVER (ORDER BY delay_rate DESC)                         AS quartile_worst_first
FROM airport_stats
ORDER BY delay_rate DESC
LIMIT 25;


-- ----------------------------------------------------------------------------
-- 6. ROUTES: worst routes per airline (ROW_NUMBER per partition)
-- ----------------------------------------------------------------------------
WITH route_stats AS (
    SELECT airline, origin, dest,
           COUNT(*)                         AS flights,
           AVG(is_delayed::int)::numeric    AS delay_rate
    FROM flights
    WHERE completed
    GROUP BY airline, origin, dest
    HAVING COUNT(*) >= 500
),
ranked AS (
    SELECT *,
           ROW_NUMBER() OVER (PARTITION BY airline ORDER BY delay_rate DESC) AS rn
    FROM route_stats
)
SELECT airline, origin || '-' || dest AS route, flights,
       ROUND(100 * delay_rate, 2) AS delay_rate_pct
FROM ranked
WHERE rn <= 3
ORDER BY airline, rn;


-- ----------------------------------------------------------------------------
-- 7. TREND: daily delay rate and a 7-day rolling average (window frame)
-- ----------------------------------------------------------------------------
WITH daily AS (
    SELECT flight_date,
           COUNT(*)                         AS flights,
           AVG(is_delayed::int)::numeric    AS delay_rate
    FROM flights
    WHERE completed
    GROUP BY flight_date
)
SELECT
    flight_date,
    flights,
    ROUND(100 * delay_rate, 2) AS delay_rate_pct,
    ROUND(100 * AVG(delay_rate) OVER (
        ORDER BY flight_date
        ROWS BETWEEN 6 PRECEDING AND CURRENT ROW), 2) AS rolling_7d_pct
FROM daily
ORDER BY flight_date;


-- ----------------------------------------------------------------------------
-- 8. WHY are flights late? Cause breakdown (only flights that were delayed)
--    BTS reports cause minutes only for flights delayed 15+ min.
-- ----------------------------------------------------------------------------
SELECT
    airline,
    ROUND(100.0 * SUM(carrier_delay_min)       / NULLIF(SUM(carrier_delay_min + weather_delay_min + nas_delay_min + security_delay_min + late_aircraft_delay_min),0), 1) AS carrier_pct,
    ROUND(100.0 * SUM(weather_delay_min)       / NULLIF(SUM(carrier_delay_min + weather_delay_min + nas_delay_min + security_delay_min + late_aircraft_delay_min),0), 1) AS weather_pct,
    ROUND(100.0 * SUM(nas_delay_min)           / NULLIF(SUM(carrier_delay_min + weather_delay_min + nas_delay_min + security_delay_min + late_aircraft_delay_min),0), 1) AS nas_pct,
    ROUND(100.0 * SUM(late_aircraft_delay_min) / NULLIF(SUM(carrier_delay_min + weather_delay_min + nas_delay_min + security_delay_min + late_aircraft_delay_min),0), 1) AS late_aircraft_pct
FROM flights
WHERE completed AND is_delayed
GROUP BY airline
ORDER BY late_aircraft_pct DESC;
-- Look for: a large "late aircraft" share means delays cascade through the
-- day, which supports advice to book early-morning flights.


-- ----------------------------------------------------------------------------
-- 9. CASCADE TEST with LAG: does one late flight predict the aircraft's next one?
--    Uses tail number; this is the most interview-worthy query here.
--    (Departure times are only hour-level, so order by date + hour.)
-- ----------------------------------------------------------------------------
WITH legs AS (
    SELECT tail_number, flight_date, sched_dep_hour, arr_delay_min, is_delayed
    FROM flights
    WHERE completed AND tail_number IS NOT NULL
),
paired AS (
    SELECT
        tail_number, flight_date, sched_dep_hour,
        is_delayed,
        LAG(is_delayed) OVER (
            PARTITION BY tail_number, flight_date
            ORDER BY sched_dep_hour)            AS prev_leg_delayed
    FROM legs
)
SELECT
    prev_leg_delayed,
    COUNT(*)                                         AS flights,
    ROUND(100.0 * AVG(is_delayed::int), 2)           AS delay_rate_pct
FROM paired
WHERE prev_leg_delayed IS NOT NULL
GROUP BY prev_leg_delayed;
-- Expected shape: if the delay rate after a delayed leg is far higher than
-- after an on-time leg, delays cascade. Report the two numbers and the gap.


-- ----------------------------------------------------------------------------
-- 10. CANCELLATIONS: rate by airline and reason (reported separately)
--     BTS codes: A=carrier, B=weather, C=NAS, D=security
-- ----------------------------------------------------------------------------
SELECT
    airline,
    COUNT(*)                                                   AS scheduled_flights,
    ROUND(100.0 * AVG(is_cancelled), 2)                        AS cancel_rate_pct,
    ROUND(100.0 * AVG((cancellation_code = 'B')::int)
          FILTER (WHERE is_cancelled = 1), 1)                  AS pct_cancels_weather
FROM flights
GROUP BY airline
HAVING COUNT(*) >= 1000
ORDER BY cancel_rate_pct DESC;


-- ----------------------------------------------------------------------------
-- 11. POWER BI EXPORT VIEWS: build the dashboard on these, not on raw rows
-- ----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_airline_summary AS
SELECT airline,
       COUNT(*) FILTER (WHERE completed)                       AS completed_flights,
       ROUND(100.0 * AVG(is_delayed::int)
             FILTER (WHERE completed), 2)                      AS delay_rate_pct,
       ROUND(100.0 * AVG(is_cancelled), 2)                     AS cancel_rate_pct
FROM flights
GROUP BY airline;

CREATE OR REPLACE VIEW v_hour_weekday AS
SELECT EXTRACT(ISODOW FROM flight_date)::int AS iso_weekday,
       sched_dep_hour,
       COUNT(*) AS flights,
       ROUND(100.0 * AVG(is_delayed::int), 2) AS delay_rate_pct
FROM flights WHERE completed
GROUP BY 1, 2;

-- Power BI: Get Data > PostgreSQL > select v_airline_summary, v_hour_weekday,
-- plus the output of queries 3, 5, 7 saved as views the same way.
