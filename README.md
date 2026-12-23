# NYC flight delays: which hours and airlines to avoid, and what still holds ten years later

![CI](https://github.com/aman-singh01/nyc-flight-delays-sql/actions/workflows/ci.yml/badge.svg)

**SQL, Python and Power BI on every flight leaving Newark, JFK and LaGuardia in 2013 (336,776) and 2023 (435,352).** Live dashboard (no install; 2013/2023 toggle, airport buttons, a "Check a flight" risk tool): **https://aman-singh01.github.io/nyc-flight-delays-sql/**. Every number below is checked by CI against the results files, and the results files are rebuilt from the public raw data on every push.

## At a glance

- **Book the first flight.** Flights leaving before 8 am were delayed 11.9% of the time against 26.7% later in the day (2013); in 2023 it was 12.2% against 22.8%.
- **A late aircraft tends to stay late.** After a late previous arrival the same plane's next departure was late 62.8% of the time against 22.9% after an on-time one. It holds with clear weather at both airports (56.9% vs 18.1%) and in 2023 (59.6% vs 20.0%).
- **Airlines differ, with the uncertainty shown.** ExpressJet (32.1%) against Delta (19.0%) is a clear gap; Delta, US Airways and Virgin America cannot be ranked against each other.
- **The risk model is a modest ranker, not a forecast.** AUC 0.67 to 0.69 on days it never saw, 0.645 when a 2013 model is tested on 2023, and it over-predicts the risky end after ten years (calibration table below).

Associations in two single years at three airports, not causes: see [Limitations](#limitations).


**Question:** Which departure times, airlines and airports have the worst on-time performance, how sure are we, and when should a traveller avoid booking?

**Data:** the nycflights13 and nycflights23 datasets (source: US Bureau of Transportation Statistics); the main analysis below is 2013, then 2013 vs 2023.
**Tools:** SQL (DuckDB; PostgreSQL-compatible), Python runner. Power BI dashboard: [`powerbi/nyc-flight-delays.pbix`](powerbi/nyc-flight-delays.pbix) (see below). Live interactive version (no Power BI needed; 2013/2023 toggle and airport buttons): **https://aman-singh01.github.io/nyc-flight-delays-sql/** ([`docs/index.html`](docs/index.html); open the file in a browser, built by `make_web_dashboard.py` from the four CSVs in `data/`).

## Findings

![Delay rate by hour, late-in/late-out, and airline intervals](docs/delay_findings.png)

Delayed = arrival 15+ minutes late. Overall, **24.5% of 327,346 completed flights were delayed** (median flight arrived 5 minutes early).

1. **Early flights are far more reliable.** Flights scheduled to leave by 7:59am were delayed 11.9% of the time against 26.7% later in the day (2.2x). The rate climbs steadily through the day to 37.4% for the 9pm hour. *So: book the first flights of the day; delays build up.*
2. **Delays cascade.** When an aircraft's previous leg that day arrived 15+ minutes late, its next departure was 15+ minutes late 62.8% of the time (n = 14,847), against 22.9% after an on-time arrival (n = 64,121). *So: a late inbound aircraft is a strong warning sign, and delays carrying over from leg to leg would help explain why early flights do better. NYC weather alone does not account for the gap: see the check below.*

   **Weather check** (`sql/03_cascade_weather_check.sql`, hourly NYC weather joined to each leg's departure). Restricting to pairs where both departures had clear weather (visibility 10 mi, no rain, wind under 15 mph; n = 41,026 of 78,968 pairs) the gap is still 56.9% (CI 55.7-58.1) vs 18.1% (CI 17.7-18.5), a 3.1x ratio against 2.7x overall. In every weather combination the late-arrival group was at least 2x as likely to depart late (clear to clear 56.9% vs 18.1%; adverse to adverse 70.1% vs 33.0%). Within clear weather the pattern holds for each of the six carriers with enough pairs (ratio 2.5x to 5.8x). It is a check against one confounder, not proof of cause: weather at the far airport, air-traffic delays and airline-wide problems are not controlled, and weather was coarsely binned.
3. **Airlines differ, with room to be sure.** ExpressJet (32.1%, 95% CI 31.7-32.5) and AirTran (34.6%, CI 33.0-36.3) were delayed most. Delta (19.0%), US Airways (18.8%) and Virgin America (18.7%) were lowest, and their intervals overlap, so they cannot be ranked against each other. ExpressJet vs Delta is a clear gap (intervals nowhere near). Regional carriers also had the highest cancellation proxy: Endeavor 5.7%, ExpressJet 5.2%, Envoy 4.7%, against 0.7% for Delta.
4. **Worst slot: Thursday evening** (41.7% delayed); best: Sunday morning (9.1%). **Worst month: December** (33.5%); **best: September** (13.7%).
5. **Airports:** EWR 26.3%, JFK 23.7%, LGA 23.1%.

**Recommendation for a traveller:** choose a morning departure, avoid Thursday and Friday evenings and December/summer peaks, and for a tight connection avoid regional carriers with high delay and cancellation rates.

## Does it still hold? 2013 vs 2023

The same definitions and queries were run on `nycflights23` (the 2023 equivalent: all flights from EWR, JFK and LGA, 435,352 rows; the R package on CRAN, derived from BTS data). `compare_years.py` prints both years side by side (`results_compare_years.txt`); the 2013 column reproduces the numbers above exactly.

| | 2013 | 2023 |
|---|---|---|
| Completed flights | 327,346 | 422,818 |
| Delay rate (arrival 15+ min late) | 24.47% | 21.27% |
| Late before 8 am / from 8 am | 11.9% / 26.7% | 12.2% / 22.8% |
| Worst / best month | December 33.5% / September 13.7% | July 35.8% / November 11.9% |
| Worst scheduled hour | 21:00 (37.4%) | 23:00 (38.9%) |
| EWR / JFK / LGA | 26.3 / 23.7 / 23.1% | 22.9 / 23.2 / 18.4% |
| Late-in, late-out (all pairs) | 62.8% vs 22.9% (2.74x) | 59.6% vs 20.0% (2.98x) |
| Late-in, late-out (clear weather at both ends) | 56.9% vs 18.1% (3.14x) | 55.7% vs 16.5% (3.38x) |

What held: mornings are safer (the gap narrowed from 2.2x to 1.9x), delays build through the day, and the late-in, late-out pattern holds and is not explained by NYC weather alone; it is, if anything, a little stronger in 2023. What changed: delays fell overall, LGA improved most, and the worst month moved from winter to summer. Airline rankings are not comparable one to one: ExpressJet and AirTran no longer exist in the 2023 file and Republic, Spirit and Allegiant appear (2023 with 1,000+ flights: Frontier 37.6% on only 1,218 flights, JetBlue 31.4%, down to Republic 13.7%). Limits: two single years, not a trend; the 2023 file is a different extract, so small definitional differences are possible; no causes are identified (the weather control covers only the NYC airports).

## Can a flight's delay risk be predicted? (model and "Check a flight" tool)

`model_delay.py` fits a logistic regression for "arrives 15+ minutes late" using only what is known before departure: hour, weekday, month, airport, airline, and whether the same aircraft's previous leg arrived late. Results are in `results_model.txt`. The live dashboard has a **Check a flight** card that runs the same model in the browser and cross-checks it against the raw rate for that airport, airline and hour.

How well does it work, on days and years it never saw? (AUC: 0.5 is a coin flip, 1.0 ranks perfectly.)

| Test | AUC |
|---|---|
| 2013 model, tested on 20% of 2013 days held out (5 random splits) | 0.67 to 0.69 |
| 2023 model, tested on 20% of 2023 days held out (5 random splits) | 0.68 to 0.71 |
| **2013 model tested on 2023** | **0.645** |

- **It is a modest ranker, not a forecast.** Delays depend on things not in the file (air-traffic holds, crew, far-end weather). Flights in the riskiest tenth of predictions were late about 45 to 54% of the time; the safest tenth about 6 to 12%.
- **Each ingredient adds a little.** On 2013 held-out days, hour alone gives 0.635, adding weekday and month 0.664, airport and airline 0.678, the previous leg 0.690, and weather at departure 0.703 (not offered in the tool, since a traveller does not know it).
- **A flexible model does not help.** Gradient boosting on the same inputs scores about the same or lower (0.691 vs 0.690 in 2013), so the simple form is not the bottleneck; missing information is.
- **It ages.** The 2013 model loses about 0.04 AUC on 2023 and over-predicts the risky end (top tenth: 48.6% predicted vs 44.6% actual). Weekday and month add nothing across years, so seasonal patterns do not transfer. Refit on new data before relying on it.
- **Odds versus probability.** In the model a late previous arrival multiplies the *odds* of being late by about 4.3 (both years, other inputs held fixed). That is a different quantity from the 2.74x change in *probability* above.
- **Association, not cause.** The model ranks risk. It does not say that changing an input would change the outcome.

**Does "40% risk" mean about 40%?** Flights were sorted into ten equal groups by predicted risk, and each group's average prediction was compared with how often its flights were actually late (decile 1 = safest tenth). On days from the same year every group is within 3 percentage points of reality; ten years later the gaps reach 4.5 points:

| Risk decile | 2013 model, 2013 held-out days (predicted / actual) | 2013 model, tested on 2023 (predicted / actual) |
|---|---|---|
| 1 | 7.3% / 8.6% | 7.5% / 12.0% |
| 2 | 11.1% / 11.9% | 11.1% / 13.4% |
| 3 | 14.1% / 13.9% | 13.8% / 14.8% |
| 4 | 16.9% / 16.8% | 16.2% / 15.7% |
| 5 | 19.8% / 18.0% | 18.7% / 17.2% |
| 6 | 23.0% / 21.5% | 21.5% / 18.9% |
| 7 | 26.7% / 23.7% | 24.6% / 21.1% |
| 8 | 31.3% / 28.7% | 28.2% / 24.9% |
| 9 | 37.5% / 36.0% | 33.5% / 30.1% |
| 10 | 53.8% / 53.0% | 48.6% / 44.6% |

Within a year the riskiest tenth was predicted at 53.8% and was late 53.0% of the time. Across ten years the safest tenth is under-predicted (7.5% predicted, 12.0% actual) and the riskiest over-predicted (48.6% vs 44.6%). Refit on recent data before using the probabilities.

Build: `python model_delay.py` (needs scikit-learn; writes `results_model.txt` and `web/model_coefs.json`), then `python make_web_dashboard.py`. The browser version is checked against scikit-learn's own predictions (agreement within 1e-6).

## Power BI dashboard

The report opens on a findings page (page 1), then the charts (page 2) and the heatmap (page 3):

![Power BI findings page](docs/powerbi_summary.png)

![Power BI dashboard: delay rate by hour, airline and month, plus the late-in/late-out cascade](docs/powerbi_dashboard.png)

A single fact table of flight and delay counts (`powerbi/data/delay_facts.csv`, 28,006 rows) feeds DAX measures, so every rate recalculates correctly under the origin slicer. Build steps and all DAX are in [`powerbi/BUILD_GUIDE.md`](powerbi/BUILD_GUIDE.md).

Checks against the SQL results: the unfiltered cards show 327K flights (327,346) and a 24.47% delay rate; selecting EWR gives 117K flights and 26.34% (and the cascade bars move to 68.8% vs 29.4%); the airline chart (carriers with at least 1,000 flights) ranks AirTran 34.6%, ExpressJet 32.1% down to Virgin America 18.7%; the cascade bars are 62.8% vs 22.9%.

The airline bars carry 95% Wilson intervals (`CI Low`/`CI High`): AirTran's is wide, the big carriers' are tight, and Delta, US Airways and Virgin America overlap, so their order should not be over-read. Page 2 is a weekday-by-hour heatmap (Thursday around 9 pm is the worst cell at 44.3%):

![Delay rate by weekday and departure hour](docs/powerbi_heatmap.png)

The late-in/late-out chart and its card respond to the origin slicer (from `cascade_by_origin.csv`, related to `origin`): with EWR selected they show 68.8% vs 29.4% (2.34x), which matches the SQL counts (3,579 of 5,204 vs 5,537 of 18,852). Known limit: the chart subtitles are Power BI's auto-generated ones.

## Method
1. Load the CSV and clean it: drop exact duplicate legs, keep 336,776 of 336,776 rows.
2. Define outcomes up front (below) and audit them.
3. Analyse with CTEs and window functions: airline rates with 95% Wilson intervals, hour and weekday patterns, worst routes per airline (`ROW_NUMBER`), monthly trend with a 3-month rolling average, and a delay-cascade test with `LAG` on the same aircraft and day.

Files: `sql/02_nycflights13_analysis.sql`, `run_analysis.py`, `make_chart.py` (builds `docs/delay_findings.png`), `results.txt` (full output). `sql/01_*` is a version for the original BTS download.

Get the data (not committed, 33 MB):
`curl -o data/nycflights13_flights.csv https://vincentarelbundock.github.io/Rdatasets/csv/nycflights13/flights.csv`

Reproduce everything (what CI runs on every push):
```
pip install -r requirements.txt
python fetch_data.py                      # downloads the four public input files into data/ and checks row counts
python -m pytest tests -q                 # rebuilds results from the raw data and checks every number in this README
cd a11y && npm ci && node check.mjs         # accessibility scan of the dashboard (needs Node and Playwright's Chromium)
```

Just the SQL: `pip install duckdb`, then
`python run_analysis.py data/nycflights13_flights.csv sql/02_nycflights13_analysis.sql`

## Definitions
- **Delayed:** arrival delay of 15 minutes or more (BTS standard).
- **Completed:** departed and has a recorded arrival delay. Delay rates use completed flights only.
- **Cancelled (proxy):** no departure time recorded. The dataset has no cancellation flag.
- **Unknown:** departed but no arrival delay (diverted or not recorded). Excluded from rates.

## Data-quality notes
| Check | Result |
|---|---|
| Rows in file / kept | 336,776 / 336,776 (no exact duplicates) |
| Completed flights | 327,346 |
| Cancelled (proxy) | 8,255 |
| Departed, outcome unknown | 1,175 |
| Missing tail number | 2,512 (excluded from the cascade test) |
| Arrival delay range | -86 to 1,272 minutes; 99th percentile 190 |

## Limitations
- **Observational, not causal.** Airlines fly different routes and times, so airline gaps partly reflect where and when they fly. I did not adjust for this.
- **Two years, three airports** (2013 and 2023, NYC only). Do not generalise to other airports or years, and two points are not a trend.
- **No delay causes** in the flights file, so the findings say *when* delays happen, not *why*. Hourly weather (a separate nycflights13 table) is used only for the cascade check.
- **Cancellations are a proxy,** and diverted flights cannot be separated from missing data.
- **Cascade test:** same aircraft, same day, consecutive legs by scheduled time. Weather at the NYC airports is checked in `sql/03`; weather at the far airport and other shared causes are not.
